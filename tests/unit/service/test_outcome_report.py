"""The outcome report, on cases run with the offline answers (no network)."""

from src.llm.fake import FakeLLMClient, load_offline_answers
from src.schemas.common import AgentName
from src.schemas.recommendation import Outcome
from src.service.case_service import submit_case
from src.service.outcome_report import (
    outcome_totals,
    rejected_item_count,
    review_flag_count,
    scenario_outcome_rows,
)
from tests.helpers import (
    FIXED_TIME,
    SYNTHETIC_DIR,
    FixedClock,
    load_scenario_raw,
    make_components,
    make_settings,
    offline_llm,
)


def _submit(components, scenario_id, llm=None):
    """Run a scenario on its offline answers; return the decided case."""
    if llm is None:
        llm = offline_llm(scenario_id)
    return submit_case(
        load_scenario_raw(scenario_id),
        scenario_id,
        llm,
        components,
        make_settings(),
        FixedClock([FIXED_TIME] * 50),
    )


def _referred_scn01_llm():
    """SCN-01's answers, except the recommender proposes REFER (allowed there)."""
    answers = load_offline_answers(SYNTHETIC_DIR, "SCN-01")
    answers[AgentName.RECOMMENDATION]["proposed_outcome"] = "REFER"
    return FakeLLMClient(answers)


def _two_scn01_runs_and_one_scn04(tmp_path):
    """SCN-04, then SCN-01 approved, then SCN-01 referred; return the rows."""
    components = make_components(tmp_path)
    cases = [
        _submit(components, "SCN-04"),
        _submit(components, "SCN-01"),
        _submit(components, "SCN-01", _referred_scn01_llm()),
    ]
    return scenario_outcome_rows(cases, SYNTHETIC_DIR)


def _final_state(tmp_path, scenario_id="SCN-01"):
    """Return a decided case's final state."""
    return _submit(make_components(tmp_path), scenario_id).final_state


# ---------- scenario_outcome_rows ----------


def test_scenario_outcome_rows_one_row_per_scenario_by_id(tmp_path):
    rows = _two_scn01_runs_and_one_scn04(tmp_path)

    assert [rows[0].scenario_id, rows[1].scenario_id] == ["SCN-01", "SCN-04"]


def test_scenario_outcome_rows_count_the_runs_of_a_scenario(tmp_path):
    rows = _two_scn01_runs_and_one_scn04(tmp_path)

    assert rows[0].runs == 2


def test_scenario_outcome_rows_take_the_expected_outcome_from_the_catalogue(tmp_path):
    rows = _two_scn01_runs_and_one_scn04(tmp_path)

    assert rows[0].expected_outcome == Outcome.APPROVE


def test_scenario_outcome_rows_list_each_runs_outcome_oldest_first(tmp_path):
    rows = _two_scn01_runs_and_one_scn04(tmp_path)

    assert rows[0].outcomes == [Outcome.APPROVE, Outcome.REFER]


def test_scenario_outcome_rows_count_the_runs_that_met_the_expectation(tmp_path):
    rows = _two_scn01_runs_and_one_scn04(tmp_path)

    assert rows[0].matched == 1


def test_scenario_outcome_rows_leave_cases_without_a_scenario_out(tmp_path):
    components = make_components(tmp_path)
    case = _submit(components, "SCN-01").model_copy(update={"scenario_id": None})

    rows = scenario_outcome_rows([case], SYNTHETIC_DIR)

    assert rows == []


# ---------- review_flag_count ----------


def test_review_flag_count_counts_considerations_marked_for_review(tmp_path):
    final_state = _final_state(tmp_path)
    final_state["risk_scoring"]["considerations"] = [
        {"warrants_human_review": True},
        {"warrants_human_review": False},
        {"warrants_human_review": True},
    ]

    assert review_flag_count(final_state) == 2


def test_review_flag_count_case_that_skipped_risk_scoring_has_none(tmp_path):
    # SCN-09 escalates after Intake, so the risk slot stays empty.
    final_state = _final_state(tmp_path, "SCN-09")

    assert review_flag_count(final_state) == 0


# ---------- rejected_item_count ----------


def test_rejected_item_count_adds_up_every_agents_rejections(tmp_path):
    final_state = _final_state(tmp_path)
    final_state["enrichment"]["rejected_llm_items"] = ["FN-01: bad", "FN-02: bad"]
    final_state["risk_scoring"]["rejected_llm_items"] = ["CN-01: bad"]

    assert rejected_item_count(final_state) == 3


def test_rejected_item_count_case_that_skipped_agents_has_none(tmp_path):
    final_state = _final_state(tmp_path, "SCN-09")

    assert rejected_item_count(final_state) == 0


# ---------- outcome_totals ----------


def test_outcome_totals_add_up_matched_runs_over_every_scenario(tmp_path):
    rows = _two_scn01_runs_and_one_scn04(tmp_path)

    totals = outcome_totals(rows)

    # SCN-01 matched 1 of 2 runs, SCN-04 1 of 1.
    assert [totals.matched, totals.runs] == [2, 3]


def test_outcome_totals_add_up_review_flags_and_rejected_items(tmp_path):
    rows = _two_scn01_runs_and_one_scn04(tmp_path)
    rows[0] = rows[0].model_copy(update={"review_flags": 2, "rejected_items": 1})
    rows[1] = rows[1].model_copy(update={"review_flags": 3, "rejected_items": 0})

    totals = outcome_totals(rows)

    assert [totals.review_flags, totals.rejected_items] == [5, 1]
