"""Turn live cases into the offline answers that `--llm fake` replays (Phase 7).

Each live attempt event keeps the model's answer, still labelled by the privacy
layer (ADR-0006). Replaying a labelled answer works because the same inputs give
the same prompt, and so the same labels. A scenario's offline file is rebuilt from
its newest live case that reached the scenario's expected result with nothing
rejected, so one off run cannot break the end-to-end tests; when none did, the
file is kept. The answers belong to the prompts they were given, so the cases
read should all have run on the current prompts.
"""

from pathlib import Path

from pydantic import JsonValue

from src.evidence.dataset import load_scenario
from src.llm.fake import write_offline_answers
from src.schemas.case import CaseRecord, SystemDecision
from src.schemas.common import AgentName
from src.schemas.scenario import ScenarioExpectation
from src.schemas.trace import CaseEvent, EventType
from src.service.case_service import latest_live_cases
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
    rejected, because the end-to-end and offline-answer tests check exactly that,
    and every agent that ran must have succeeded.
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
            f"reason codes {', '.join(decision.reason_codes)}, "
            f"expected {', '.join(expected.reason_codes)}"
        )
    problems.extend(failure_problems(case.final_state))
    problems.extend(rejection_problems(case.final_state))
    for event in events:
        if event.type != EventType.ATTEMPT_SUCCEEDED:
            continue
        # A call (it has a deployment) whose answer was not kept: the case was
        # recorded before Phase 7, so its file would lose this agent's answer.
        if "deployment" in event.payload and "llm_output" not in event.payload:
            problems.append(f"{event.agent}: the model's answer was not saved")
    return problems


def failure_problems(final_state: dict[str, JsonValue]) -> list[str]:
    """Return a line when an agent failed for good, or no line otherwise.

    SCN-08 is expected to end that way, but its file must still hold answers
    for every agent: the offline tests and a run with --fault none replay them.
    """
    escalation = final_state["escalation"]
    if not isinstance(escalation, dict):
        return []
    # Read as plain data, not as an Escalation: cases saved before Phase 8 hold
    # only the reason code, and no agent failed in them.
    if "failed_agent" not in escalation or escalation["failed_agent"] is None:
        return []
    return [
        f"{escalation['failed_agent']} failed, so there is no answer for it "
        "or the agents after it"
    ]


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

    Only the latest `latest` decided live cases are read; a case from a JSON file
    has no scenario to save. Fake cases are left out: their answers are the
    offline answers already.
    """
    by_scenario: dict[str, list[CaseRecord]] = {}
    for case in latest_live_cases(store, latest):
        if case.scenario_id is None:
            continue
        if case.scenario_id not in by_scenario:
            by_scenario[case.scenario_id] = []
        by_scenario[case.scenario_id].append(case)
    lines = []
    for scenario_id in sorted(by_scenario):
        lines.append(
            save_scenario_answers(
                store, synthetic_data_dir, scenario_id, by_scenario[scenario_id]
            )
        )
    return lines


def save_scenario_answers(
    store: CaseStore,
    synthetic_data_dir: Path,
    scenario_id: str,
    cases: list[CaseRecord],
) -> str:
    """Save the answers of a scenario's newest case that qualifies; describe it.

    The model may choose REFER where the gates also allow DENY or APPROVE, so
    one run can miss the expectation while an earlier run met it. When no case
    qualifies, the current file is kept and the newest case's problems are given.

    Args:
        store: the case store holding the cases' events.
        synthetic_data_dir: the data folder with the catalogue and offline files.
        scenario_id: the scenario whose file may be rewritten.
        cases: the scenario's live cases, oldest first.
    """
    expected = load_scenario(synthetic_data_dir, scenario_id).expected
    newest_problems: list[str] = []
    for case in reversed(cases):
        events = store.load_events(case.case_id)
        problems = answer_problems(case, events, expected)
        if not problems:
            answers = answers_from_events(events)
            write_offline_answers(synthetic_data_dir, scenario_id, answers)
            return f"{scenario_id}: saved from case {case.case_id}"
        if not newest_problems:
            newest_problems = problems
    return (
        f"{scenario_id}: kept the current file; newest case {cases[-1].case_id}: "
        + "; ".join(newest_problems)
    )
