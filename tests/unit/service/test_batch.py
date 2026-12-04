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


def _run(tmp_path, ids, settings=None):
    """Run a batch of scenarios two at a time; return the store and the lines."""
    if settings is None:
        settings = make_settings()
    components = make_components(tmp_path)
    lines = run_batch(
        ids, components, settings, FixedClock([FIXED_TIME] * 200), concurrency=2
    )
    return components.store, lines


def _broken_scn01_settings(tmp_path):
    """Settings whose data folder gives SCN-01 an answer Intake cannot read."""
    folder = tmp_path / "synthetic"
    shutil.copytree(SYNTHETIC_DIR, folder)
    (folder / "offline_llm_responses" / "SCN-01.json").write_text(
        '{"intake": {"not_a_field": 1}}'
    )
    return make_settings(synthetic_data_dir=folder)


def _unscripted_scn01_settings(tmp_path):
    """Settings whose data folder has no answers at all for SCN-01.

    The fake client then raises KeyError, an error no agent turns into one of
    our LLM errors, like a bug or a locked database would.
    """
    folder = tmp_path / "synthetic"
    shutil.copytree(SYNTHETIC_DIR, folder)
    (folder / "offline_llm_responses" / "SCN-01.json").write_text("{}")
    return make_settings(synthetic_data_dir=folder)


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


def test_run_batch_failed_case_still_lets_the_others_finish(tmp_path):
    settings = _broken_scn01_settings(tmp_path)

    store, _ = _run(tmp_path, ["SCN-01", "SCN-04"], settings)

    assert len(list_cases(store, CaseStatus.DECIDED)) == 1


def test_run_batch_failed_case_line_says_it_stopped(tmp_path):
    settings = _broken_scn01_settings(tmp_path)

    _, lines = _run(tmp_path, ["SCN-01"], settings)

    assert "stopped" in lines[0]


def test_run_batch_unexpected_error_still_lets_the_others_finish(tmp_path):
    settings = _unscripted_scn01_settings(tmp_path)

    store, _ = _run(tmp_path, ["SCN-01", "SCN-04"], settings)

    assert len(list_cases(store, CaseStatus.DECIDED)) == 1


def test_run_batch_unexpected_error_line_names_the_error(tmp_path):
    settings = _unscripted_scn01_settings(tmp_path)

    _, lines = _run(tmp_path, ["SCN-01"], settings)

    assert "stopped (unexpected KeyError)" in lines[0]
