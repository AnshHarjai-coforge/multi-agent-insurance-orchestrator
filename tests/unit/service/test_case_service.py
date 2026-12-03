import pytest

from src.schemas.trace import EventType
from src.service.build import build_llm
from src.service.case_service import (
    SpendingCapError,
    get_case,
    get_case_events,
    submit_case,
)
from tests.helpers import (
    FIXED_TIME,
    ExplodingLLMClient,
    FixedClock,
    load_scenario_raw,
    make_case_record,
    make_components,
    make_settings,
    make_succeeded_event,
    offline_llm,
)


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


def test_submit_case_application_without_an_id_raises_value_error(tmp_path):
    components = make_components(tmp_path)
    clock = FixedClock([FIXED_TIME] * 50)

    with pytest.raises(ValueError):
        submit_case(
            {"applicant": {}}, None, offline_llm(), components, make_settings(), clock
        )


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
