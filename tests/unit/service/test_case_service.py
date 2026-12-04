import json

import pytest

from src.schemas.case import CaseStatus
from src.schemas.recommendation import Outcome
from src.schemas.trace import EventType
from src.service.build import build_llm
from src.service.case_service import (
    SpendingCapError,
    get_case,
    get_case_events,
    latest_live_cases,
    list_cases,
    submit_case,
    validate_application_payload,
)
from tests.helpers import (
    FIXED_TIME,
    SYNTHETIC_DIR,
    ExplodingLLMClient,
    FixedClock,
    load_scenario_raw,
    make_case_record,
    make_components,
    make_settings,
    make_succeeded_event,
    offline_llm,
    scenario_ids,
)

# Structurally wrong: the applicant is a name instead of a section, and the
# mileage is a word. It holds the name "Jordan Reyes".
WRONG_TYPES = json.loads((SYNTHETIC_DIR / "invalid/wrong_types.json").read_text())


def _submit(components, settings=None, llm=None, scenario_id="SCN-01"):
    """Submit a scenario's application with a fixed clock; return the case."""
    if settings is None:
        settings = make_settings()
    if llm is None:
        llm = offline_llm(scenario_id)
    clock = FixedClock([FIXED_TIME] * 50)
    raw = load_scenario_raw(scenario_id)
    return submit_case(raw, scenario_id, llm, components, settings, clock)


def _spend_up_to(components, cost_usd):
    """Record an earlier live case whose one LLM call cost cost_usd."""
    components.store.create_case(make_case_record("C-OLD", llm_mode="foundry"))
    components.store.append_event(make_succeeded_event("C-OLD", 1, cost_usd))


def _case_ids(records):
    """Return the case IDs of a list of cases, in list order."""
    case_ids = []
    for record in records:
        case_ids.append(record.case_id)
    return case_ids


def _without(payload, field):
    """Return a copy of a payload with one top-level field left out."""
    copy = dict(payload)
    del copy[field]
    return copy


def _event_types(components, case_id):
    """Return the type of every event of a case, in order."""
    types = []
    for event in get_case_events(components.store, case_id):
        types.append(event.type)
    return types


# ---------- submit_case ----------


def test_submit_case_saves_the_final_state(tmp_path):
    components = make_components(tmp_path)

    record = _submit(components)

    assert record.final_state["enrichment"] != {}


def test_submit_case_records_case_submitted_before_the_agents(tmp_path):
    components = make_components(tmp_path)

    record = _submit(components)

    assert _event_types(components, record.case_id)[0] == EventType.CASE_SUBMITTED


def test_submit_case_stores_the_application_id(tmp_path):
    components = make_components(tmp_path)

    record = _submit(components)

    assert get_case(components.store, record.case_id).application_id == "APP-1001"


def test_submit_case_stores_the_scenario_id(tmp_path):
    components = make_components(tmp_path)

    record = _submit(components)

    assert record.scenario_id == "SCN-01"


def test_submit_case_stores_the_llm_mode(tmp_path):
    components = make_components(tmp_path)

    record = _submit(components)

    assert record.llm_mode == "fake"


def test_submit_case_case_id_starts_with_c_and_the_date(tmp_path):
    components = make_components(tmp_path)

    record = _submit(components)

    assert record.case_id.startswith("C-20261203-")


def test_submit_case_gives_each_submission_its_own_case_id(tmp_path):
    components = make_components(tmp_path)
    first = _submit(components)

    second = _submit(components)

    assert second.case_id != first.case_id


def test_submit_case_with_langsmith_off_stores_no_run_id(tmp_path):
    components = make_components(tmp_path)

    record = _submit(components)

    assert record.langsmith_run_id is None


def test_submit_case_marks_the_case_decided(tmp_path):
    components = make_components(tmp_path)

    record = _submit(components)

    assert record.status == CaseStatus.DECIDED


def test_submit_case_stores_the_outcome_of_an_approved_case(tmp_path):
    components = make_components(tmp_path)

    record = _submit(components)

    assert record.outcome == Outcome.APPROVE


def test_submit_case_stores_refer_for_an_escalated_case(tmp_path):
    components = make_components(tmp_path)

    record = _submit(components, scenario_id="SCN-09")

    assert record.outcome == Outcome.REFER


def test_submit_case_stores_the_decision_time(tmp_path):
    components = make_components(tmp_path)

    record = _submit(components)

    assert record.decided_at == FIXED_TIME


def test_submit_case_saves_the_decision_in_the_final_state(tmp_path):
    components = make_components(tmp_path)

    record = _submit(components)

    assert record.final_state["system_decision"]["outcome"] == "APPROVE"


def test_submit_case_records_case_decided_last(tmp_path):
    components = make_components(tmp_path)

    record = _submit(components)

    assert _event_types(components, record.case_id)[-1] == EventType.CASE_DECIDED


def test_submit_case_structurally_wrong_payload_raises_value_error(tmp_path):
    components = make_components(tmp_path)
    clock = FixedClock([FIXED_TIME] * 50)

    with pytest.raises(ValueError):
        submit_case(
            WRONG_TYPES, None, offline_llm(), components, make_settings(), clock
        )


def test_submit_case_structurally_wrong_payload_creates_no_case(tmp_path):
    components = make_components(tmp_path)
    clock = FixedClock([FIXED_TIME] * 50)
    with pytest.raises(ValueError):
        submit_case(
            WRONG_TYPES, None, offline_llm(), components, make_settings(), clock
        )

    records = list_cases(components.store, None)

    assert records == []


def test_submit_case_application_without_an_id_raises_value_error(tmp_path):
    components = make_components(tmp_path)
    clock = FixedClock([FIXED_TIME] * 50)

    with pytest.raises(ValueError):
        submit_case(
            {"applicant": {}}, None, offline_llm(), components, make_settings(), clock
        )


# ---------- validate_application_payload ----------


@pytest.mark.parametrize("scenario_id", scenario_ids(), ids=str)
def test_validate_application_payload_scenario_application_has_no_problems(
    scenario_id,
):
    problems = validate_application_payload(load_scenario_raw(scenario_id))

    assert problems == []


def test_validate_application_payload_wrong_types_gives_one_line_per_bad_field():
    problems = validate_application_payload(WRONG_TYPES)

    assert len(problems) == 2


def test_validate_application_payload_line_names_the_fields_path():
    problems = validate_application_payload(WRONG_TYPES)

    assert "vehicle/annual_mileage" in problems[1]


def test_validate_application_payload_lines_hold_no_submitted_value():
    problems = validate_application_payload(WRONG_TYPES)

    assert "Jordan" not in " ".join(problems)


def test_validate_application_payload_missing_id_is_a_problem():
    payload = _without(load_scenario_raw("SCN-01"), "application_id")

    problems = validate_application_payload(payload)

    assert "application_id" in problems[0]


# ---------- list_cases ----------


def test_list_cases_returns_every_submitted_case(tmp_path):
    components = make_components(tmp_path)
    first = _submit(components)
    second = _submit(components, scenario_id="SCN-09")

    records = list_cases(components.store, None)

    assert sorted(_case_ids(records)) == sorted([first.case_id, second.case_id])


def test_list_cases_running_leaves_out_decided_cases(tmp_path):
    components = make_components(tmp_path)
    _submit(components)

    records = list_cases(components.store, CaseStatus.RUNNING)

    assert records == []


# ---------- latest_live_cases ----------


def _stored_case(components, case_id, llm_mode="foundry", decided=True):
    """Store a case directly, decided (APPROVE) unless asked otherwise."""
    components.store.create_case(make_case_record(case_id, llm_mode))
    if decided:
        components.store.finish_case(case_id, {}, Outcome.APPROVE, FIXED_TIME)


def test_latest_live_cases_leaves_fake_cases_out(tmp_path):
    components = make_components(tmp_path)
    _stored_case(components, "C-1", llm_mode="fake")

    records = latest_live_cases(components.store, 5)

    assert records == []


def test_latest_live_cases_leaves_unfinished_cases_out(tmp_path):
    components = make_components(tmp_path)
    _stored_case(components, "C-1", decided=False)

    records = latest_live_cases(components.store, 5)

    assert records == []


def test_latest_live_cases_keeps_the_latest_ones_oldest_first(tmp_path):
    components = make_components(tmp_path)
    _stored_case(components, "C-1")
    _stored_case(components, "C-2")
    _stored_case(components, "C-3")

    records = latest_live_cases(components.store, 2)

    assert _case_ids(records) == ["C-2", "C-3"]


# ---------- spending cap ----------


def test_submit_case_live_at_the_cap_raises_spending_cap_error(tmp_path):
    components = make_components(tmp_path)
    _spend_up_to(components, 350.0)
    settings = make_settings(llm_mode="foundry")

    with pytest.raises(SpendingCapError):
        # The exploding client proves no LLM call is made once the cap is hit.
        _submit(components, settings, ExplodingLLMClient())


def test_submit_case_live_under_the_cap_runs_the_case(tmp_path):
    components = make_components(tmp_path)
    _spend_up_to(components, 349.0)
    settings = make_settings(llm_mode="foundry")

    record = _submit(components, settings)

    assert record.final_state["enrichment"] != {}


def test_submit_case_fake_mode_ignores_the_cap(tmp_path):
    components = make_components(tmp_path)
    _spend_up_to(components, 350.0)

    record = _submit(components)

    assert record.final_state["enrichment"] != {}


# ---------- build_llm ----------


def test_build_llm_fake_mode_answers_with_the_scenarios_offline_answers():
    llm = build_llm(make_settings(llm_mode="fake"), "SCN-01")

    assert llm.answers == offline_llm("SCN-01").answers


def test_build_llm_fake_mode_without_a_scenario_raises_value_error():
    with pytest.raises(ValueError):
        build_llm(make_settings(llm_mode="fake"), None)


def test_build_llm_foundry_mode_without_a_key_raises_value_error():
    settings = make_settings(
        llm_mode="foundry",
        anthropic_foundry_resource="my-resource",
        anthropic_foundry_api_key=None,
    )

    with pytest.raises(ValueError):
        build_llm(settings, "SCN-01")
