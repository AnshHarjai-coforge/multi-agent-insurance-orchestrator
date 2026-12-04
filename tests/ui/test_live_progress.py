"""A live run must finish and save its decision even when the page stops mid-run.

Streamlit stops a script (a reload, a closed tab, a click during the run) by
raising StopException or RerunException at the script's next drawing call. During
a run that call is the listener redrawing the strip. These tests make the strip
raise that signal part-way through, as Streamlit would.
"""

import pytest
from streamlit.runtime.scriptrunner import RerunException, StopException

from src.schemas.case import CaseStatus
from src.service.build import build_components
from src.service.case_service import list_cases
from src.ui import new_case
from tests.helpers import load_scenario_raw, make_settings


def _stop_on_third_draw(signal):
    """Return a strip drawer that raises signal the third time it is called."""
    calls = []

    def draw(*args):
        calls.append(args)
        if len(calls) == 3:
            raise signal

    return draw


def _run(tmp_path, monkeypatch, signal):
    """Run SCN-01 offline with a strip that stops; return the case store's parts."""
    settings = make_settings(database_path=tmp_path / "underwriting.sqlite")
    components = build_components(settings)
    monkeypatch.setattr(new_case, "show_strip", _stop_on_third_draw(signal))
    try:
        new_case.run_case(
            settings, components, load_scenario_raw("SCN-01"), "SCN-01", None
        )
    except (StopException, RerunException):
        pass
    return components


def test_run_case_stopped_mid_run_still_saves_the_decision(tmp_path, monkeypatch):
    components = _run(tmp_path, monkeypatch, StopException())

    case = list_cases(components.store, None)[0]

    assert case.status == CaseStatus.DECIDED


def test_run_case_rerun_requested_mid_run_still_saves_the_decision(
    tmp_path, monkeypatch
):
    components = _run(tmp_path, monkeypatch, RerunException(None))

    case = list_cases(components.store, None)[0]

    assert case.status == CaseStatus.DECIDED


def test_run_case_passes_the_stop_on_once_the_case_is_saved(tmp_path, monkeypatch):
    settings = make_settings(database_path=tmp_path / "underwriting.sqlite")
    components = build_components(settings)
    monkeypatch.setattr(new_case, "show_strip", _stop_on_third_draw(StopException()))

    with pytest.raises(StopException):
        new_case.run_case(
            settings, components, load_scenario_raw("SCN-01"), "SCN-01", None
        )
