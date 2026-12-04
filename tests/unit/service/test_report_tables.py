"""The cost report's tables as text, shared by scripts/cost_report.py and the app."""

from src.schemas.common import AgentName
from src.schemas.cost_report import AgentCostRow, CaseCostRow, CostSummary
from src.schemas.recommendation import Outcome
from src.service.report_tables import (
    agent_table,
    case_table,
    csv_text,
    dollars,
    markdown_table,
    seconds,
    summary_table,
    unknown_tokens_note,
)


def _case_row(unknown_token_attempts=0):
    """Return one measured case: 24 s wall, 23.5 s in agents, 23.48 s in the model."""
    return CaseCostRow(
        case_id="C-1",
        scenario_id="SCN-01",
        outcome=Outcome.APPROVE,
        wall_ms=24_000,
        agent_ms=23_500,
        llm_ms=23_480,
        llm_calls=4,
        input_tokens=15_000,
        output_tokens=2_500,
        cost_usd=0.0812,
        retries=0,
        retry_overhead_ms=0,
        retry_cost_usd=0.0,
        unknown_token_attempts=unknown_token_attempts,
    )


def _agent_row():
    """Return one agent across the cases, with a quarter of the cost."""
    return AgentCostRow(
        agent=AgentName.INTAKE,
        attempts=2,
        mean_ms=2_500.0,
        p50_ms=2_400,
        p95_ms=2_600,
        mean_llm_ms=2_490.0,
        llm_calls=2,
        input_tokens=5_200,
        output_tokens=190,
        cost_usd=0.0123,
        cost_share=0.25,
    )


def _summary():
    """Return the totals of 13 cases."""
    return CostSummary(
        cases=13,
        mean_wall_ms=35_100.0,
        p50_wall_ms=33_000,
        p95_wall_ms=50_300,
        total_cost_usd=1.2675,
        mean_cost_usd=0.0975,
        p95_cost_usd=0.13,
        cases_per_hour=199.4,
    )


# ---------- number formats ----------


def test_seconds_shows_milliseconds_as_seconds_with_one_decimal():
    assert seconds(1_234) == "1.2"


def test_dollars_shows_four_decimals():
    assert dollars(0.0761) == "0.0761"


# ---------- tables ----------


def test_case_table_starts_with_the_headings():
    lines = case_table([_case_row()])

    assert lines[0][0] == "case"


def test_case_table_python_ms_is_agent_time_minus_model_time():
    lines = case_table([_case_row()])

    assert lines[1][6] == "20"


def test_unknown_tokens_note_without_unknown_tokens_is_none():
    note = unknown_tokens_note([_case_row()])

    assert note is None


def test_unknown_tokens_note_counts_the_attempts_over_all_cases():
    note = unknown_tokens_note([_case_row(2), _case_row(3)])

    assert note is not None and note.startswith("5 failed attempts")


def test_agent_table_shows_the_cost_share_as_a_percentage():
    lines = agent_table([_agent_row()])

    assert lines[1][9] == "25%"


def test_summary_table_shows_cases_per_hour_as_a_whole_number():
    lines = summary_table(_summary())

    assert lines[1][7] == "199"


# ---------- Markdown and CSV ----------


def test_markdown_table_gives_a_titled_markdown_table():
    text = markdown_table("Totals", [["a", "b"], ["1", "2"]])

    assert text == "### Totals\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"


def test_csv_text_gives_one_line_per_table_line():
    text = csv_text([["a", "b"], ["1", "2"]])

    assert text == "a,b\n1,2\n"


def test_csv_text_quotes_a_value_holding_a_comma():
    text = csv_text([["note"], ["late, then fine"]])

    assert text == 'note\n"late, then fine"\n'
