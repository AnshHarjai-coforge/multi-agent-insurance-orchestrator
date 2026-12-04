"""Rebuilding a scenario's offline answers from a live case.

A "live" case here is a foundry-mode case answered by the offline client, so no
test touches the network: its events look exactly like a live run's.
"""

import shutil

from src.llm.fake import FakeLLMClient, load_offline_answers
from src.llm.faults import FaultInjectingLLMClient
from src.schemas.common import AgentName
from src.schemas.recommendation import Outcome, ReasonCode
from src.schemas.scenario import FaultPlan
from src.schemas.trace import EventType
from src.service.case_service import get_case_events
from src.service.offline_answers import (
    answer_problems,
    answers_from_events,
    failure_problems,
    save_offline_answers,
)
from tests.helpers import (
    SYNTHETIC_DIR,
    load_scenarios,
    make_components,
    make_settings,
    offline_llm,
    submit_scenario,
)


def _live_settings():
    """Settings that record a case as live (foundry), as a real live run would."""
    return make_settings(llm_mode="foundry")


def _expected(scenario_id):
    """Return a scenario's expected result from the catalogue."""
    for scenario in load_scenarios():
        if scenario.scenario_id == scenario_id:
            return scenario.expected
    raise KeyError(scenario_id)


def _synthetic_dir(tmp_path):
    """Return a data folder with the real catalogue and no offline answers yet."""
    folder = tmp_path / "synthetic"
    (folder / "offline_llm_responses").mkdir(parents=True)
    shutil.copy(SYNTHETIC_DIR / "scenarios.json", folder / "scenarios.json")
    return folder


def _failed_live_scn08(tmp_path):
    """Run SCN-08 live with its fault plan: risk scoring fails, the case escalates.

    Returns the components and the case.
    """
    components = make_components(tmp_path)
    plan = FaultPlan(agent=AgentName.RISK_SCORING, timeouts=3)
    llm = FaultInjectingLLMClient(offline_llm("SCN-08"), plan)
    record = submit_scenario(components, "SCN-08", llm, _live_settings())
    return components, record


def _live_case(tmp_path, scenario_id="SCN-01"):
    """Run a scenario as a live case; return its components, record and events."""
    components = make_components(tmp_path)
    record = submit_scenario(components, scenario_id, settings=_live_settings())
    return components, record, get_case_events(components.store, record.case_id)


# ---------- answers_from_events ----------


def test_answers_from_events_keeps_one_answer_per_agent_that_called_the_model(
    tmp_path,
):
    _, _, events = _live_case(tmp_path)

    answers = answers_from_events(events)

    assert list(answers) == [
        AgentName.INTAKE,
        AgentName.ENRICHMENT,
        AgentName.RISK_SCORING,
        AgentName.RECOMMENDATION,
    ]


def test_answers_from_events_agent_that_skipped_the_model_has_no_answer(tmp_path):
    # SCN-09's application is unprocessable, so Intake never calls the model.
    _, _, events = _live_case(tmp_path, "SCN-09")

    answers = answers_from_events(events)

    assert answers == {}


# ---------- answer_problems ----------


def test_answer_problems_case_that_met_its_expectation_has_none(tmp_path):
    _, record, events = _live_case(tmp_path)

    problems = answer_problems(record, events, _expected("SCN-01"))

    assert problems == []


def test_answer_problems_other_outcome_is_a_problem(tmp_path):
    _, record, events = _live_case(tmp_path)
    expected = _expected("SCN-01").model_copy(update={"outcome": Outcome.DENY})

    problems = answer_problems(record, events, expected)

    assert len(problems) == 1


def test_answer_problems_other_reason_codes_are_a_problem(tmp_path):
    _, record, events = _live_case(tmp_path)
    expected = _expected("SCN-01").model_copy(
        update={"reason_codes": [ReasonCode.PIPELINE_FAILURE]}
    )

    problems = answer_problems(record, events, expected)

    assert len(problems) == 1


def test_answer_problems_rejected_llm_items_are_a_problem(tmp_path):
    _, record, events = _live_case(tmp_path)
    record.final_state["enrichment"]["rejected_llm_items"] = ["FN-09: unknown source"]

    problems = answer_problems(record, events, _expected("SCN-01"))

    assert len(problems) == 1


def test_answer_problems_model_call_without_a_saved_answer_is_a_problem(tmp_path):
    # Cases recorded before Phase 7 have no llm_output on their events.
    _, record, events = _live_case(tmp_path)
    for event in events:
        if event.type == EventType.ATTEMPT_SUCCEEDED:
            event.payload.pop("llm_output", None)
            break

    problems = answer_problems(record, events, _expected("SCN-01"))

    assert len(problems) == 1


# ---------- save_offline_answers ----------


def test_save_offline_answers_replays_to_the_same_final_state(tmp_path):
    components, record, _ = _live_case(tmp_path)
    synthetic_dir = _synthetic_dir(tmp_path)

    save_offline_answers(components.store, synthetic_dir, 1)

    replay_llm = FakeLLMClient(load_offline_answers(synthetic_dir, "SCN-01"))
    replay = submit_scenario(components, "SCN-01", replay_llm)
    assert replay.final_state == record.final_state


def test_save_offline_answers_leaves_fake_cases_out(tmp_path):
    components = make_components(tmp_path)
    submit_scenario(components, "SCN-01")
    synthetic_dir = _synthetic_dir(tmp_path)

    save_offline_answers(components.store, synthetic_dir, 1)

    assert not (synthetic_dir / "offline_llm_responses" / "SCN-01.json").exists()


def test_save_offline_answers_keeps_the_file_when_the_case_missed_its_expectation(
    tmp_path,
):
    # Without its fault plan, SCN-08 is approved, not referred.
    components, _, _ = _live_case(tmp_path, "SCN-08")
    synthetic_dir = _synthetic_dir(tmp_path)

    save_offline_answers(components.store, synthetic_dir, 1)

    assert not (synthetic_dir / "offline_llm_responses" / "SCN-08.json").exists()


def test_answer_problems_case_whose_agent_failed_is_not_saved(tmp_path):
    components, record = _failed_live_scn08(tmp_path)
    events = get_case_events(components.store, record.case_id)

    problems = answer_problems(record, events, _expected("SCN-08"))

    assert problems == [
        "risk_scoring failed, so there is no answer for it or the agents after it"
    ]


def test_save_offline_answers_keeps_the_file_when_an_agent_failed(tmp_path):
    components, _ = _failed_live_scn08(tmp_path)
    synthetic_dir = _synthetic_dir(tmp_path)

    save_offline_answers(components.store, synthetic_dir, 1)

    assert not (synthetic_dir / "offline_llm_responses" / "SCN-08.json").exists()


def test_save_offline_answers_looks_only_at_the_latest_cases(tmp_path):
    components = make_components(tmp_path)
    submit_scenario(components, "SCN-01", settings=_live_settings())
    submit_scenario(components, "SCN-04", settings=_live_settings())
    synthetic_dir = _synthetic_dir(tmp_path)

    save_offline_answers(components.store, synthetic_dir, 1)

    assert not (synthetic_dir / "offline_llm_responses" / "SCN-01.json").exists()


def test_save_offline_answers_uses_the_newest_case_that_met_its_expectation(
    tmp_path,
):
    components = make_components(tmp_path)
    good = submit_scenario(components, "SCN-01", settings=_live_settings())
    # A newer SCN-01 case where the model proposed REFER, which the gates allow.
    answers = load_offline_answers(SYNTHETIC_DIR, "SCN-01")
    answers[AgentName.RECOMMENDATION]["proposed_outcome"] = "REFER"
    submit_scenario(components, "SCN-01", FakeLLMClient(answers), _live_settings())
    synthetic_dir = _synthetic_dir(tmp_path)

    lines = save_offline_answers(components.store, synthetic_dir, 2)

    assert lines == [f"SCN-01: saved from case {good.case_id}"]


def test_save_offline_answers_returns_one_line_per_scenario(tmp_path):
    components = make_components(tmp_path)
    submit_scenario(components, "SCN-01", settings=_live_settings())
    submit_scenario(components, "SCN-08", settings=_live_settings())
    synthetic_dir = _synthetic_dir(tmp_path)

    lines = save_offline_answers(components.store, synthetic_dir, 2)

    assert len(lines) == 2


def test_failure_problems_escalation_recorded_before_phase_8_gives_no_problem():
    # Cases saved before Phase 8 hold only the reason code in their escalation.
    final_state = {"escalation": {"reason_code": "INVALID_APPLICATION"}}

    problems = failure_problems(final_state)

    assert problems == []
