"""Turn live cases into the offline answers that `--llm fake` replays (Phase 7).

Each live attempt event keeps the model's answer, still labelled by the privacy
layer (ADR-0006). Replaying a labelled answer works because the same inputs give
the same prompt, and so the same labels. A scenario's offline file is rebuilt from
its newest live case, but only when that case reached the scenario's expected
result with nothing rejected, so one off run cannot break the end-to-end tests.
"""

from pathlib import Path

from pydantic import JsonValue

from src.evidence.dataset import load_scenario
from src.llm.fake import write_offline_answers
from src.schemas.case import CaseRecord, CaseStatus, SystemDecision
from src.schemas.common import AgentName
from src.schemas.scenario import ScenarioExpectation
from src.schemas.trace import CaseEvent, EventType
from src.storage.case_store import CaseStore


def answers_from_events(events: list[CaseEvent]) -> dict[AgentName, JsonValue]:
    """Return the model's answer for each agent that called it, keyed by agent.

    An agent that skipped its model call (Intake on an unprocessable application)
    or never ran (after an escalation) has no answer.
    """
    answers: dict[AgentName, JsonValue] = {}
    for event in events:
        if event.type != EventType.ATTEMPT_SUCCEEDED or event.agent is None:
            continue
        if "llm_output" in event.payload:
            answers[event.agent] = event.payload["llm_output"]
    return answers


def answer_problems(
    case: CaseRecord, events: list[CaseEvent], expected: ScenarioExpectation
) -> list[str]:
    """List why a case's answers should not replace a scenario's offline file.

    The answers must give the expected outcome and reason codes with nothing
    rejected, because the end-to-end and offline-answer tests check exactly that.
    An empty list means the answers can be saved.
    """
    if case.final_state is None:
        return ["the case has no final state"]
    problems = []
    decision = SystemDecision.model_validate(case.final_state["system_decision"])
    if decision.outcome != expected.outcome:
        problems.append(f"outcome {decision.outcome}, expected {expected.outcome}")
    if decision.reason_codes != expected.reason_codes:
        problems.append(
            f"reason codes {decision.reason_codes}, expected {expected.reason_codes}"
        )
    problems.extend(rejection_problems(case.final_state))
    for event in events:
        if event.type != EventType.ATTEMPT_SUCCEEDED:
            continue
        # A call (it has a deployment) whose answer was not kept: the case was
        # recorded before Phase 7, so its file would lose this agent's answer.
        if "deployment" in event.payload and "llm_output" not in event.payload:
            problems.append(f"{event.agent}: the model's answer was not saved")
    return problems


def rejection_problems(final_state: dict[str, JsonValue]) -> list[str]:
    """Return one line for each agent that rejected some of the model's items."""
    problems = []
    for agent in AgentName:
        slot = final_state[agent]
        # An agent that never ran has an empty slot, with nothing to check.
        if not isinstance(slot, dict) or slot == {}:
            continue
        rejected = slot["rejected_llm_items"]
        if isinstance(rejected, list) and rejected != []:
            problems.append(f"{agent} rejected {len(rejected)} of the model's items")
    return problems


def save_offline_answers(
    store: CaseStore, synthetic_data_dir: Path, latest: int
) -> list[str]:
    """Rewrite the offline files from the latest live cases; return one line each.

    Only the latest `latest` decided live cases that came from a scenario are
    read, and each scenario's newest one is used. Fake cases are left out: their
    answers are the offline answers already.
    """
    live_cases = []
    for case in store.list_cases(CaseStatus.DECIDED):
        if case.llm_mode == "foundry" and case.scenario_id is not None:
            live_cases.append(case)
    first = len(live_cases) - latest
    if first < 0:
        first = 0
    # Cases come oldest first, so a later case of a scenario replaces an earlier.
    newest: dict[str, CaseRecord] = {}
    for case in live_cases[first:]:
        newest[str(case.scenario_id)] = case
    lines = []
    for scenario_id in sorted(newest):
        lines.append(
            save_case_answers(
                store, synthetic_data_dir, scenario_id, newest[scenario_id]
            )
        )
    return lines


def save_case_answers(
    store: CaseStore, synthetic_data_dir: Path, scenario_id: str, case: CaseRecord
) -> str:
    """Write one case's answers as its scenario's offline file, if they qualify.

    Returns a line saying what was done, or why the current file was kept.
    """
    events = store.load_events(case.case_id)
    expected = load_scenario(synthetic_data_dir, scenario_id).expected
    problems = answer_problems(case, events, expected)
    if problems:
        return (
            f"{scenario_id}: kept the current file; case {case.case_id}: "
            + "; ".join(problems)
        )
    write_offline_answers(synthetic_data_dir, scenario_id, answers_from_events(events))
    return f"{scenario_id}: saved from case {case.case_id}"
