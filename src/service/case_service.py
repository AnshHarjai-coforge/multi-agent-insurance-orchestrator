"""The case service: the functions scripts and the UI call to run and read cases (J.1).

The cost report is in src/service/cost_report.py, and batches in batch.py.
"""

import uuid
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import langsmith
from langchain_core.runnables import RunnableConfig
from pydantic import JsonValue, ValidationError

from src.config import Settings
from src.evidence.dataset import (
    describe_validation_error,
    load_catalogue,
    load_scenario_application,
)
from src.llm.client import LLMClient
from src.observability.recorder import TraceRecorder
from src.orchestration.context import RunContext
from src.orchestration.graph import build_graph
from src.schemas.application import RawApplication
from src.schemas.case import CaseRecord, CaseStatus, SystemDecision
from src.schemas.common import AgentName
from src.schemas.scenario import Scenario
from src.schemas.trace import CaseEvent, EventType, TraceRow
from src.service.build import Components
from src.storage.case_store import CaseStore


class SpendingCapError(Exception):
    """Measured live spend has reached the project cap, so no live case may start."""


def check_spending_cap(store: CaseStore, max_budget_usd: float) -> None:
    """Refuse to start a live case once measured live spend reaches the cap (M.5).

    A case that starts under the cap may finish slightly over it. Cases that run
    at the same time (a batch) each pass this check before any of them records
    its cost, so the total can pass the cap by up to one case per case running.

    Raises:
        SpendingCapError: the recorded live spend is at or above the cap.
    """
    spend = store.live_spend_usd()
    if spend >= max_budget_usd:
        raise SpendingCapError(
            f"measured live spend ${spend:.2f} has reached the cap "
            f"${max_budget_usd:.2f}; raise MAX_BUDGET_USD to continue"
        )


def new_case_id(now: datetime) -> str:
    """Return a new case ID such as C-20261203-1A2B3C4D: the date and 8 random hex.

    The random part keeps two submissions of the same application apart.
    """
    return f"C-{now:%Y%m%d}-{uuid.uuid4().hex[:8].upper()}"


def run_config(
    case_id: str,
    application_id: str,
    scenario_id: str | None,
    policy_version: str,
    langsmith_run_id: uuid.UUID | None,
) -> RunnableConfig:
    """Return the graph run's name, tags and metadata, which LangSmith shows (M.1).

    RunnableConfig is the dictionary shape LangGraph's invoke() takes for these.

    The values are identifiers only, never case data.
    """
    tags = []
    if scenario_id is not None:
        tags.append(scenario_id)
    config: RunnableConfig = {
        "run_name": f"underwrite {case_id}",
        "tags": tags,
        "metadata": {
            "case_id": case_id,
            "application_id": application_id,
            "scenario_id": scenario_id,
            "policy_version": policy_version,
        },
    }
    # Choosing the root run's ID up front lets the case row link to it (J.2).
    if langsmith_run_id is not None:
        config["run_id"] = langsmith_run_id
    return config


def run_graph(
    application_raw: dict[str, JsonValue],
    context: RunContext,
    config: RunnableConfig,
    langsmith_client: langsmith.Client | None,
    langsmith_project: str,
) -> dict[str, Any]:
    """Run the graph on an application, traced to LangSmith when a client is given.

    Returns the graph's final state.
    """
    # tracing_context turns LangSmith tracing on or off for this run only and
    # names the client to send to. enabled=False also overrides a
    # LANGSMITH_TRACING variable in the environment, so Settings decides.
    with langsmith.tracing_context(
        enabled=langsmith_client is not None,
        client=langsmith_client,
        project_name=langsmith_project,
    ):
        final_state: dict[str, Any] = build_graph(context.settings).invoke(
            {"application_raw": application_raw}, config=config, context=context
        )
    return final_state


def submit_case(
    application_raw: dict[str, JsonValue],
    scenario_id: str | None,
    llm: LLMClient,
    components: Components,
    settings: Settings,
    clock: Callable[[], datetime],
    listener: Callable[[CaseEvent], None] | None = None,
) -> CaseRecord:
    """Create a case, run the pipeline on it, save its decision and return it.

    The case row (RUNNING) and the case.submitted event are written before the
    graph runs, so a crash leaves a RUNNING case with no decision. When the graph
    finishes, the final state, the outcome and the decision time are saved and
    the case becomes DECIDED.

    Args:
        application_raw: the application as submitted.
        scenario_id: the scenario it came from, or None for a JSON file.
        llm: the client the agents call; settings.llm_mode says which kind.
        components: the case store, records and policy.
        settings: prices, models, effort and the spending cap.
        clock: returns the current time; tests pass a fixed one.
        listener: hears each event of the case as it is saved, on this thread;
            the app passes one to show progress live. None for scripts.

    Raises:
        ValueError: the application's structure is wrong (see
            validate_application_payload); no case is created.
        SpendingCapError: a live case would start with the cap already reached.

    An agent that fails for good does not raise: the error handler escalates the
    case, which is decided REFER with the failure recorded in its escalation.
    """
    problems = validate_application_payload(application_raw)
    if problems:
        raise ValueError("the application's structure is wrong: " + "; ".join(problems))
    application_id = str(application_raw["application_id"])
    if settings.llm_mode == "foundry":
        check_spending_cap(components.store, settings.max_budget_usd)
    now = clock()
    case_id = new_case_id(now)
    langsmith_run_id = None
    if components.langsmith is not None:
        langsmith_run_id = uuid.uuid4()
    record = CaseRecord(
        case_id=case_id,
        application_id=application_id,
        scenario_id=scenario_id,
        llm_mode=settings.llm_mode,
        submitted_at=now,
        final_state=None,
        langsmith_run_id=None if langsmith_run_id is None else str(langsmith_run_id),
        status=CaseStatus.RUNNING,
        outcome=None,
        decided_at=None,
    )
    components.store.create_case(record)
    recorder = TraceRecorder(
        components.store.append_event, case_id, settings, clock, listener
    )
    recorder.case_submitted()
    context = RunContext(llm, components.sources, components.policy, recorder, settings)
    policy_version = components.policy.meta.policy_version
    config = run_config(
        case_id, application_id, scenario_id, policy_version, langsmith_run_id
    )
    final_state = run_graph(
        application_raw,
        context,
        config,
        components.langsmith,
        settings.langsmith_project,
    )
    decision = SystemDecision.model_validate(final_state["system_decision"])
    components.store.finish_case(case_id, final_state, decision.outcome, clock())
    return components.store.load_case(case_id)


def validate_application_payload(payload: dict[str, JsonValue]) -> list[str]:
    """Check a payload has the structure of an application (PRD J.1).

    Returns one problem line per bad field, with its path; an empty list means
    the structure is fine. Bad values inside a good structure (an impossible
    date, a short VIN) are not problems here: Intake finds and reports those.
    The lines name fields and problems only, never the submitted values.
    """
    try:
        RawApplication.model_validate(payload)
    except ValidationError as error:
        return describe_validation_error("application", error)
    return []


def list_cases(store: CaseStore, status: CaseStatus | None) -> list[CaseRecord]:
    """Return every case, or only RUNNING or DECIDED ones, oldest first.

    It only passes the call on to the store, because scripts and the UI may not
    import src/storage/ (P.3).
    """
    return store.list_cases(status)


def list_scenarios(synthetic_data_dir: Path) -> list[Scenario]:
    """Return every scenario in the catalogue, for the app's scenario cards.

    It only passes the call on, because the UI may not import src/evidence/ (P.3).
    """
    return load_catalogue(synthetic_data_dir).scenarios


def scenario_application(
    synthetic_data_dir: Path, scenario_id: str
) -> dict[str, JsonValue]:
    """Return the application a scenario runs.

    It only passes the call on, because the UI may not import src/evidence/ (P.3).

    Raises:
        ValueError: no scenario has this ID.
    """
    return load_scenario_application(synthetic_data_dir, scenario_id)


def get_case(store: CaseStore, case_id: str) -> CaseRecord:
    """Return one case, for the scripts and the UI, which may not read the store.

    Raises:
        KeyError: no case has this case_id.
    """
    return store.load_case(case_id)


def latest_live_cases(store: CaseStore, latest: int) -> list[CaseRecord]:
    """Return the latest decided live (foundry) cases, at most `latest`, oldest first.

    Fake cases are left out, because they cost nothing and their timings mean
    nothing (M.4); so are unfinished cases, which have no decision time.
    """
    live_cases = []
    for case in store.list_cases(CaseStatus.DECIDED):
        if case.llm_mode == "foundry":
            live_cases.append(case)
    first = len(live_cases) - latest
    if first < 0:
        first = 0
    return live_cases[first:]


def get_case_events(store: CaseStore, case_id: str) -> list[CaseEvent]:
    """Return a case's timeline in order, for the trace view and the UI."""
    return store.load_events(case_id)


# The payload fields a finished attempt copies onto its row, when present.
ROW_FIELDS = [
    "deployment",
    "input_tokens",
    "output_tokens",
    "cost_usd",
    "llm_duration_ms",
    "error_type",
    "retryable",
]


def trace_rows(events: list[CaseEvent]) -> list[TraceRow]:
    """Turn a case's events into one row per agent attempt, in the order they ran.

    Each attempt_started event opens a row; its succeeded or failed event finishes
    it. A row that never finishes stays "unfinished" (the run crashed or is still
    going). A skipped agent gets a "skipped" row with no attempt, so the table
    names all four agents. Case events (submitted, escalated, decided) give no row.
    """
    rows: list[TraceRow] = []
    for event in events:
        if event.agent is None:
            continue
        if event.type == EventType.AGENT_SKIPPED:
            rows.append(new_row(event.agent, None, "skipped", event.ts))
        elif event.attempt is None:
            continue
        elif event.type == EventType.ATTEMPT_STARTED:
            rows.append(new_row(event.agent, event.attempt, "unfinished", event.ts))
        else:
            index = open_row_index(rows, event.agent, event.attempt)
            rows[index] = finished_row(rows[index], event)
    return rows


def new_row(
    agent: AgentName, attempt: int | None, status: str, started_at: datetime
) -> TraceRow:
    """Return a row with nothing measured yet: a started attempt, or a skipped agent."""
    return TraceRow(
        agent=agent,
        attempt=attempt,
        status=status,
        started_at=started_at,
        duration_ms=None,
        deployment=None,
        input_tokens=None,
        output_tokens=None,
        cost_usd=None,
        llm_duration_ms=None,
        error_type=None,
        retryable=None,
    )


def open_row_index(rows: list[TraceRow], agent: AgentName, attempt: int) -> int:
    """Return the position of the unfinished row for this agent and attempt.

    Raises:
        ValueError: no such row, so a finish event came without its start.
    """
    for index in range(len(rows)):
        row = rows[index]
        same_attempt = row.agent == agent and row.attempt == attempt
        if same_attempt and row.status == "unfinished":
            return index
    raise ValueError(f"{agent} attempt {attempt} finished without starting")


def finished_row(row: TraceRow, event: CaseEvent) -> TraceRow:
    """Return the row finished by a succeeded or failed event: status, time, tokens."""
    values = row.model_dump()
    values["status"] = "failed"
    if event.type == EventType.ATTEMPT_SUCCEEDED:
        values["status"] = "succeeded"
    gap = event.ts - row.started_at
    values["duration_ms"] = round(gap.total_seconds() * 1000)
    for field in ROW_FIELDS:
        if field in event.payload:
            values[field] = event.payload[field]
    # model_validate checks each copied payload value has the row's type.
    return TraceRow.model_validate(values)
