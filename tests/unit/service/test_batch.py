"""Running many scenarios as a batch, on the offline answers (no network)."""

import shutil

import pytest

from src.schemas.case import CaseStatus
from src.service.batch import batch_scenario_ids, run_batch
from src.service.case_service import list_cases
from tests.helpers import (
    FIXED_TIME,
    SYNTHETIC_DIR,
    FixedClock,
    make_components,
    make_settings,
    scenario_ids,
)


def _results(tmp_path, ids, settings=None, fault_flag=None):
    """Run a batch of scenarios two at a time; return the store and the results."""
    if settings is None:
        settings = make_settings()
    components = make_components(tmp_path)
    results = run_batch(
        ids,
        components,
        settings,
        FixedClock([FIXED_TIME] * 200),
        concurrency=2,
        fault_flag=fault_flag,
    )
    return components.store, results


def _run(tmp_path, ids, settings=None, fault_flag=None):
    """Run a batch of scenarios two at a time; return the store and the lines."""
    store, results = _results(tmp_path, ids, settings, fault_flag)
    lines = []
    for result in results:
        lines.append(result.line)
    return store, lines


def _copied_data_settings(tmp_path):
    """Return settings whose data folder is a copy the test may change."""
    folder = tmp_path / "synthetic"
    shutil.copytree(SYNTHETIC_DIR, folder)
    return make_settings(synthetic_data_dir=folder), folder


def _missing_scn01_answers_settings(tmp_path):
    """Settings whose data folder has no offline answers file for SCN-01.

    The case then stops before it starts, with FileNotFoundError.
    """
    settings, folder = _copied_data_settings(tmp_path)
    (folder / "offline_llm_responses" / "SCN-01.json").unlink()
    return settings


def _unreadable_scn01_answers_settings(tmp_path):
    """Settings whose SCN-01 answers file holds a number instead of an object.

    Reading it raises TypeError outside any agent, an error the batch does not
    expect, like a bug or a locked database would.
    """
    settings, folder = _copied_data_settings(tmp_path)
    (folder / "offline_llm_responses" / "SCN-01.json").write_text("5")
    return settings


def _unscripted_scn01_settings(tmp_path):
    """Settings whose SCN-01 answers file is empty, so Intake's LLM call fails.

    The agent fails for good, so the case escalates instead of stopping.
    """
    settings, folder = _copied_data_settings(tmp_path)
    (folder / "offline_llm_responses" / "SCN-01.json").write_text("{}")
    return settings


# ---------- batch_scenario_ids ----------


def test_batch_scenario_ids_all_gives_every_scenario_in_catalogue_order():
    ids = batch_scenario_ids(SYNTHETIC_DIR, "all", 1)

    assert ids == scenario_ids()


def test_batch_scenario_ids_reads_a_comma_separated_list():
    ids = batch_scenario_ids(SYNTHETIC_DIR, "SCN-01,SCN-04", 1)

    assert ids == ["SCN-01", "SCN-04"]


def test_batch_scenario_ids_repeat_runs_the_whole_list_again():
    ids = batch_scenario_ids(SYNTHETIC_DIR, "SCN-01,SCN-04", 2)

    assert ids == ["SCN-01", "SCN-04", "SCN-01", "SCN-04"]


def test_batch_scenario_ids_unknown_scenario_raises_value_error():
    with pytest.raises(ValueError):
        batch_scenario_ids(SYNTHETIC_DIR, "SCN-01,SCN-99", 1)


def test_batch_scenario_ids_repeat_below_one_raises_value_error():
    with pytest.raises(ValueError):
        batch_scenario_ids(SYNTHETIC_DIR, "SCN-01", 0)


# ---------- run_batch ----------


def test_run_batch_decides_every_case(tmp_path):
    store, _ = _run(tmp_path, ["SCN-01", "SCN-04", "SCN-09"])

    assert len(list_cases(store, CaseStatus.DECIDED)) == 3


def test_run_batch_returns_one_line_per_case_in_order(tmp_path):
    _, lines = _run(tmp_path, ["SCN-01", "SCN-04"])

    assert [lines[0][:6], lines[1][:6]] == ["SCN-01", "SCN-04"]


def test_run_batch_line_names_the_outcome(tmp_path):
    _, lines = _run(tmp_path, ["SCN-04"])

    assert "REFER" in lines[0]


def test_run_batch_stopped_case_still_lets_the_others_finish(tmp_path):
    settings = _missing_scn01_answers_settings(tmp_path)

    store, _ = _run(tmp_path, ["SCN-01", "SCN-04"], settings)

    assert len(list_cases(store, CaseStatus.DECIDED)) == 1


def test_run_batch_stopped_case_line_says_it_stopped(tmp_path):
    settings = _missing_scn01_answers_settings(tmp_path)

    _, lines = _run(tmp_path, ["SCN-01"], settings)

    assert "stopped" in lines[0]


def test_run_batch_unexpected_error_still_lets_the_others_finish(tmp_path):
    settings = _unreadable_scn01_answers_settings(tmp_path)

    store, _ = _run(tmp_path, ["SCN-01", "SCN-04"], settings)

    assert len(list_cases(store, CaseStatus.DECIDED)) == 1


def test_run_batch_unexpected_error_line_names_the_error(tmp_path):
    settings = _unreadable_scn01_answers_settings(tmp_path)

    _, lines = _run(tmp_path, ["SCN-01"], settings)

    assert "stopped (unexpected TypeError)" in lines[0]


def test_run_batch_failed_agent_line_shows_the_escalation(tmp_path):
    settings = _unscripted_scn01_settings(tmp_path)

    _, lines = _run(tmp_path, ["SCN-01"], settings)

    assert "REFER (PIPELINE_FAILURE)" in lines[0]


def test_run_batch_applies_each_scenarios_fault_plan(tmp_path):
    _, lines = _run(tmp_path, ["SCN-08"])

    assert "REFER (PIPELINE_FAILURE)" in lines[0]


def test_run_batch_fault_flag_none_turns_the_scenarios_plan_off(tmp_path):
    _, lines = _run(tmp_path, ["SCN-08"], fault_flag="none")

    assert "APPROVE" in lines[0]


def test_run_batch_fault_flag_applies_to_every_case(tmp_path):
    _, lines = _run(tmp_path, ["SCN-01", "SCN-04"], fault_flag="intake:3")

    assert [lines[0].split()[2], lines[1].split()[2]] == ["REFER", "REFER"]


# ---------- run_batch: decided or not ----------


def test_run_batch_decided_case_is_marked_decided(tmp_path):
    _, results = _results(tmp_path, ["SCN-01"])

    assert results[0].decided is True


def test_run_batch_escalated_case_is_marked_decided(tmp_path):
    # An escalated case ends REFER, a complete outcome (PRD S, check d).
    _, results = _results(tmp_path, ["SCN-08"])

    assert results[0].decided is True


def test_run_batch_stopped_case_is_marked_not_decided(tmp_path):
    settings = _missing_scn01_answers_settings(tmp_path)

    _, results = _results(tmp_path, ["SCN-01"], settings)

    assert results[0].decided is False


def test_run_batch_unexpected_error_case_is_marked_not_decided(tmp_path):
    settings = _unreadable_scn01_answers_settings(tmp_path)

    _, results = _results(tmp_path, ["SCN-01"], settings)

    assert results[0].decided is False
