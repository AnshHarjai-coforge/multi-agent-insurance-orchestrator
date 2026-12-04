"""Smoke tests for the Streamlit app (PRD L, O), offline only.

AppTest runs the app's script in this process, without a browser. The app always
gets test settings: fake LLM, a case store in the test's folder, LangSmith off.
AppTest can switch only between pages that are files, so the New Case tests run
the whole app (New Case is its first page), and the other pages are run on
their own through a small script that calls the page function.
"""

import json

import pytest
from streamlit.testing.v1 import AppTest

from src.schemas.common import AgentName
from src.service.build import (
    Components,
    build_components,
    build_llm,
    choose_fault_plan,
)
from src.service.case_service import submit_case
from tests.helpers import (
    FIXED_TIME,
    SYNTHETIC_DIR,
    FixedClock,
    load_scenario_raw,
    make_case_record,
    make_settings,
    offline_llm,
)

# A first run imports Streamlit, LangGraph and Pydantic, which takes a few seconds.
TIMEOUT_SECONDS = 60


def _settings(tmp_path):
    """Return test settings with the case store in the test's folder."""
    return make_settings(database_path=tmp_path / "underwriting.sqlite")


def _app(settings):
    """The whole app, as AppTest runs it."""
    from src.ui.app import main

    main(settings)


def _case_detail(settings, case_id):
    """The Case Detail page on its own, opened on one case."""
    import streamlit as st

    from src.service.build import build_components
    from src.ui.case_detail import show_case_detail

    st.query_params["case"] = case_id
    show_case_detail(settings, build_components(settings))


def _runs_costs(settings):
    """The Runs & Costs page on its own."""
    from src.service.build import build_components
    from src.ui.runs_costs import show_runs_costs

    show_runs_costs(settings, build_components(settings))


def _start(script, *args):
    """Run a script once in AppTest and return the test app."""
    app = AppTest.from_function(script, args=args, default_timeout=TIMEOUT_SECONDS)
    app.run()
    return app


def _submit(settings, scenario_id, llm=None) -> str:
    """Run a scenario through the service with its fault plan; return its case ID.

    The LLM defaults to the one settings.llm_mode asks for.
    """
    components: Components = build_components(settings)
    if llm is None:
        plan = choose_fault_plan(SYNTHETIC_DIR, scenario_id, None)
        llm = build_llm(settings, scenario_id, plan)
    clock = FixedClock([FIXED_TIME] * 60)
    raw = load_scenario_raw(scenario_id)
    record = submit_case(raw, scenario_id, llm, components, settings, clock)
    return record.case_id


def _texts(app):
    """Return every text the app wrote in Markdown, captions and alerts."""
    texts = []
    for element in app.markdown:
        texts.append(element.value)
    for element in app.caption:
        texts.append(element.value)
    for element in app.success:
        texts.append(element.value)
    for element in app.warning:
        texts.append(element.value)
    for element in app.error:
        texts.append(element.value)
    for element in app.info:
        texts.append(element.value)
    return "\n".join(texts)


def _button(app, label):
    """Return the button with this label."""
    for button in app.button:
        if button.label == label:
            return button
    raise AssertionError(f"no button labelled {label}")


def _choose_scenario(app, scenario_id):
    """Pick a scenario card and rerun."""
    _button(app, f"Use {scenario_id}").click().run()


def _radio(app, label):
    """Return the radio group with this label."""
    for radio in app.radio:
        if radio.label == label:
            return radio
    raise AssertionError(f"no radio labelled {label}")


def _trace_of(tmp_path, scenario_id, agent):
    """Open Case Detail on a new case of the scenario, showing one agent's trace."""
    settings = _settings(tmp_path)
    case_id = _submit(settings, scenario_id)
    app = _start(_case_detail, settings, case_id)
    for pills in app.pills:
        if pills.key == "trace_agent":
            pills.set_value(agent).run()
            return app
    raise AssertionError("no agent picker in the Pipeline Trace tab")


# ---------- New Case ----------


def test_app_opens_on_the_new_case_page(tmp_path):
    app = _start(_app, _settings(tmp_path))

    assert app.title[0].value == "New Case"


def test_new_case_offline_scenario_run_shows_the_outcome_banner(tmp_path):
    app = _start(_app, _settings(tmp_path))
    _choose_scenario(app, "SCN-01")

    _button(app, "Run").click().run()

    assert "APPROVE" in app.success[0].value


def test_new_case_failed_agent_shows_failed_attempts_in_the_strip(tmp_path):
    app = _start(_app, _settings(tmp_path))
    _choose_scenario(app, "SCN-08")

    _button(app, "Run").click().run()

    assert "failed 3/3" in _texts(app)


def test_new_case_pasted_json_with_wrong_types_lists_problems_by_field_path(tmp_path):
    app = _start(_app, _settings(tmp_path))
    app.radio[0].set_value("Paste JSON").run()
    wrong = (SYNTHETIC_DIR / "invalid/wrong_types.json").read_text()

    app.text_area[0].input(wrong).run()

    assert "/vehicle/annual_mileage" in str(app.dataframe[0].value)


def test_new_case_pasted_json_that_does_not_parse_says_so(tmp_path):
    app = _start(_app, _settings(tmp_path))
    app.radio[0].set_value("Paste JSON").run()

    app.text_area[0].input("{not json").run()

    assert "not valid JSON" in app.error[0].value


def test_new_case_pasted_json_list_says_it_must_be_one_object(tmp_path):
    app = _start(_app, _settings(tmp_path))
    app.radio[0].set_value("Paste JSON").run()

    app.text_area[0].input("[]").run()

    assert "must be one object" in app.error[0].value


def test_new_case_timeout_control_escalates_the_case(tmp_path):
    app = _start(_app, _settings(tmp_path))
    _choose_scenario(app, "SCN-01")
    _radio(app, "Failures").set_value("Make an agent time out").run()
    app.number_input[0].set_value(3).run()

    _button(app, "Run").click().run()

    assert "PIPELINE_FAILURE" in _texts(app)


def test_new_case_offline_pasted_application_cannot_run(tmp_path):
    app = _start(_app, _settings(tmp_path))
    app.radio[0].set_value("Paste JSON").run()

    app.text_area[0].input(json.dumps(load_scenario_raw("SCN-01"))).run()

    assert _button(app, "Run").disabled


# ---------- Case Detail ----------


@pytest.mark.parametrize("scenario_id", ["SCN-01", "SCN-04", "SCN-08", "SCN-09"])
def test_case_detail_shows_the_case_without_an_error(tmp_path, scenario_id):
    settings = _settings(tmp_path)
    case_id = _submit(settings, scenario_id)

    app = _start(_case_detail, settings, case_id)

    assert not app.exception


def test_case_detail_has_the_seven_tabs(tmp_path):
    settings = _settings(tmp_path)
    case_id = _submit(settings, "SCN-04")

    app = _start(_case_detail, settings, case_id)

    labels = []
    for tab in app.tabs:
        labels.append(tab.label)
    assert labels == [
        "Decision",
        "Risk",
        "Evidence",
        "Application & Facts",
        "Pipeline Trace",
        "Full Trace",
        "Cost",
    ]


def test_case_detail_escalated_case_names_the_failed_agent(tmp_path):
    settings = _settings(tmp_path)
    case_id = _submit(settings, "SCN-08")

    app = _start(_case_detail, settings, case_id)

    assert "risk_scoring failed (timeout) after 3 attempts" in _texts(app)


def test_case_detail_failed_agent_says_how_many_attempts_failed(tmp_path):
    app = _trace_of(tmp_path, "SCN-08", AgentName.RISK_SCORING)

    assert "failed after 3/3 attempts" in _texts(app)


def test_case_detail_failed_agent_shows_each_attempts_error(tmp_path):
    app = _trace_of(tmp_path, "SCN-08", AgentName.RISK_SCORING)

    assert "attempt 3 · claude-opus-5 · timeout" in _texts(app)


def test_case_detail_skipped_agent_says_it_made_no_attempt(tmp_path):
    app = _trace_of(tmp_path, "SCN-08", AgentName.RECOMMENDATION)

    assert "made no attempt (skipped)" in _texts(app)


def test_case_detail_skipped_agent_says_it_was_not_run(tmp_path):
    app = _trace_of(tmp_path, "SCN-08", AgentName.RECOMMENDATION)

    assert "Not run: the case escalated before this agent." in _texts(app)


def _full_trace_of(tmp_path, scenario_id, agent, step):
    """Open Case Detail on a new case, at one agent's step in Full Trace."""
    settings = _settings(tmp_path)
    case_id = _submit(settings, scenario_id)
    app = _start(_case_detail, settings, case_id)
    for pills in app.pills:
        if pills.key == "full_agent":
            pills.set_value(agent).run()
    for control in app.segmented_control:
        if control.key == "full_step":
            control.set_value(step).run()
    return app


def test_case_detail_full_trace_check_step_counts_the_rejected_items(tmp_path):
    app = _full_trace_of(tmp_path, "SCN-04", AgentName.ENRICHMENT, "Check")

    assert "0 model items rejected" in _texts(app)


def test_case_detail_full_trace_failed_agent_has_no_result(tmp_path):
    app = _full_trace_of(tmp_path, "SCN-08", AgentName.RISK_SCORING, "Claude")

    assert "This agent has no result: it failed or was skipped." in _texts(app)


def test_case_detail_case_with_no_decision_says_so(tmp_path):
    # A case the run left unfinished, like one stopped mid-run before Phase 9's fix.
    settings = _settings(tmp_path)
    build_components(settings).store.create_case(make_case_record())

    app = _start(_case_detail, settings, "C-1")

    assert "This case has no decision" in _texts(app)


def test_case_detail_case_saved_before_phase_8_still_shows(tmp_path):
    # Escalations saved before Phase 8 hold only the reason code.
    settings = _settings(tmp_path)
    case_id = _submit(settings, "SCN-08")
    components = build_components(settings)
    case = components.store.load_case(case_id)
    final_state = dict(case.final_state)
    final_state["escalation"] = {"reason_code": "PIPELINE_FAILURE"}
    components.store.finish_case(case_id, final_state, case.outcome, case.decided_at)

    app = _start(_case_detail, settings, case_id)

    assert not app.exception


def test_case_detail_without_cases_says_there_are_none(tmp_path):
    app = _start(_case_detail, _settings(tmp_path), "C-NONE")

    assert "No cases yet" in _texts(app)


# ---------- Runs & Costs ----------


def test_runs_costs_lists_every_case(tmp_path):
    settings = _settings(tmp_path)
    first = _submit(settings, "SCN-01")
    second = _submit(settings, "SCN-04")

    app = _start(_runs_costs, settings)

    cases = list(app.dataframe[0].value["case"])
    assert sorted(cases) == sorted([first, second])


def test_runs_costs_without_live_cases_explains_costs_need_live_runs(tmp_path):
    settings = _settings(tmp_path)
    _submit(settings, "SCN-01")

    app = _start(_runs_costs, settings)

    assert "No decided live cases yet" in _texts(app)


def test_runs_costs_with_a_live_case_shows_the_per_agent_table(tmp_path):
    # Recorded as a live case, but answered by the offline LLM: nothing is called.
    settings = make_settings(
        database_path=tmp_path / "underwriting.sqlite", llm_mode="foundry"
    )
    _submit(settings, "SCN-01", offline_llm("SCN-01"))

    app = _start(_runs_costs, settings)

    assert "Per agent" in _texts(app)
