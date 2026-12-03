"""The case service: the functions scripts and the UI call to run and read cases (J.1).

Phase 5 has the parts the two-agent pipeline needs; Phase 6 adds the rest of J.1.
"""

import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any

from langchain_core.runnables import RunnableConfig
from pydantic import JsonValue

from src.config import Settings
from src.llm.client import LLMClient
from src.observability.recorder import TraceRecorder
from src.orchestration.context import RunContext
from src.orchestration.graph import build_graph
from src.schemas.case import CaseRecord
from src.schemas.trace import CaseEvent
from src.service.build import Components
from src.storage.case_store import CaseStore


class SpendingCapError(Exception):
    """Measured live spend has reached the project cap, so no live case may start."""


def check_spending_cap(store: CaseStore, max_budget_usd: float) -> None:
    """Refuse to start a live case once measured live spend reaches the cap (M.5).

    A case that starts under the cap may finish slightly over it.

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
    case_id: str, application_id: str, scenario_id: str | None, policy_version: str
) -> RunnableConfig:
    """Return the graph run's name, tags and metadata, which LangSmith shows (M.1).

    RunnableConfig is the dictionary shape LangGraph's invoke() takes for these.

    The values are identifiers only, never case data.
    """
    tags = []
    if scenario_id is not None:
        tags.append(scenario_id)
    return {
        "run_name": f"underwrite {case_id}",
        "tags": tags,
        "metadata": {
            "case_id": case_id,
            "application_id": application_id,
            "scenario_id": scenario_id,
            "policy_version": policy_version,
        },
    }


def submit_case(
    application_raw: dict[str, JsonValue],
    scenario_id: str | None,
    llm: LLMClient,
    components: Components,
    settings: Settings,
    clock: Callable[[], datetime],
) -> CaseRecord:
    """Create a case, run the pipeline on it, save the final state and return it.

    The case row and the case.submitted event are written before the graph runs,
    so a crash leaves a case with no final state.

    Args:
        application_raw: the application as submitted.
        scenario_id: the scenario it came from, or None for a JSON file.
        llm: the client the agents call; settings.llm_mode says which kind.
        components: the case store, records and policy.
        settings: prices, models, effort and the spending cap.
        clock: returns the current time; tests pass a fixed one.

    Raises:
        ValueError: the application has no application_id.
        SpendingCapError: a live case would start with the cap already reached.
        RetryableError, NonRetryableError: an agent failed (no retries until
            Phase 8); its failed attempt is already recorded.
    """
    if "application_id" not in application_raw:
        raise ValueError("the application has no application_id")
    application_id = str(application_raw["application_id"])
    if settings.llm_mode == "foundry":
        check_spending_cap(components.store, settings.max_budget_usd)
    now = clock()
    case_id = new_case_id(now)
    record = CaseRecord(
        case_id=case_id,
        application_id=application_id,
        scenario_id=scenario_id,
        llm_mode=settings.llm_mode,
        submitted_at=now,
        final_state=None,
        langsmith_run_id=None,
    )
    components.store.create_case(record)
    recorder = TraceRecorder(components.store, case_id, settings, clock)
    recorder.case_submitted()
    context = RunContext(llm, components.sources, components.policy, recorder, settings)
    config = run_config(
        case_id,
        application_id,
        scenario_id,
        components.policy.meta.policy_version,
    )
    final_state: dict[str, Any] = build_graph().invoke(
        {"application_raw": application_raw}, config=config, context=context
    )
    components.store.save_final_state(case_id, final_state)
    return components.store.load_case(case_id)


def get_case(store: CaseStore, case_id: str) -> CaseRecord:
    """Return one case, for the scripts and the UI, which may not read the store.

    Raises:
        KeyError: no case has this case_id.
    """
    return store.load_case(case_id)


def get_case_events(store: CaseStore, case_id: str) -> list[CaseEvent]:
    """Return a case's timeline in order, for the trace view and the UI."""
    return store.load_events(case_id)
