"""The app's tables show a dash, never the word None, for a missing value."""

from src.schemas.common import AgentName
from src.schemas.trace import TraceRow
from src.ui.runs_costs import run_table
from src.ui.trace_tabs import attempt_table
from tests.helpers import FIXED_TIME, make_case_record


def _skipped_row():
    """Return the row of an agent that never ran: nearly every value is missing."""
    return TraceRow(
        agent=AgentName.RECOMMENDATION,
        attempt=None,
        status="skipped",
        started_at=FIXED_TIME,
        duration_ms=None,
        deployment=None,
        input_tokens=None,
        output_tokens=None,
        cost_usd=None,
        llm_duration_ms=None,
        error_type=None,
        retryable=None,
    )


# ---------- run_table ----------


def test_run_table_case_from_a_file_shows_a_dash_for_its_scenario():
    case = make_case_record()
    case.scenario_id = None

    table = run_table([case])

    assert table["scenario"] == ["—"]


# ---------- attempt_table ----------


def test_attempt_table_skipped_agent_shows_a_dash_for_its_attempt():
    table = attempt_table([_skipped_row()])

    assert table["attempt"] == ["—"]


def test_attempt_table_skipped_agent_shows_a_dash_for_its_model():
    table = attempt_table([_skipped_row()])

    assert table["model"] == ["—"]


def test_attempt_table_unknown_tokens_show_a_dash():
    table = attempt_table([_skipped_row()])

    assert [table["in tokens"], table["out tokens"]] == [["—"], ["—"]]


def test_attempt_table_unknown_cost_shows_a_dash():
    table = attempt_table([_skipped_row()])

    assert table["cost $"] == ["—"]


def test_attempt_table_attempt_without_an_error_shows_a_dash():
    table = attempt_table([_skipped_row()])

    assert table["error"] == ["—"]
