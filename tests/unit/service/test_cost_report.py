"""The cost and latency report, on hand-made cases with hand-computed numbers."""

from datetime import timedelta

import pytest

from src.schemas.case import CaseRecord, CaseStatus
from src.schemas.common import AgentName
from src.schemas.recommendation import Outcome
from src.schemas.trace import TraceRow
from src.service.cost_report import (
    agent_cost_rows,
    case_cost_row,
    cost_summary,
    nearest_rank,
)
from tests.helpers import FIXED_TIME


def _case(case_id="C-1", submitted_s=0, wall_s=24):
    """A decided live case submitted submitted_s after the fixed time."""
    submitted = FIXED_TIME + timedelta(seconds=submitted_s)
    return CaseRecord(
        case_id=case_id,
        application_id="APP-1001",
        scenario_id="SCN-01",
        llm_mode="foundry",
        submitted_at=submitted,
        final_state={},
        langsmith_run_id=None,
        status=CaseStatus.DECIDED,
        outcome=Outcome.APPROVE,
        decided_at=submitted + timedelta(seconds=wall_s),
    )


def _row(agent, duration_ms, llm_ms, input_tokens, output_tokens, cost_usd):
    """A succeeded attempt that called Sonnet."""
    return TraceRow(
        agent=agent,
        attempt=1,
        status="succeeded",
        started_at=FIXED_TIME,
        duration_ms=duration_ms,
        deployment="claude-sonnet-5",
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost_usd,
        llm_duration_ms=llm_ms,
        error_type=None,
        retryable=None,
    )


def _no_call_row(agent, duration_ms):
    """A succeeded attempt that made no LLM call (Intake on SCN-09)."""
    return TraceRow(
        agent=agent,
        attempt=1,
        status="succeeded",
        started_at=FIXED_TIME,
        duration_ms=duration_ms,
        deployment=None,
        input_tokens=None,
        output_tokens=None,
        cost_usd=None,
        llm_duration_ms=None,
        error_type=None,
        retryable=None,
    )


def _skipped_row(agent):
    """An agent the case skipped after an escalation."""
    return TraceRow(
        agent=agent,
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


def _one_case_rows():
    """Intake 2 s and enrichment 6 s with calls; recommendation skipped."""
    return [
        _row(AgentName.INTAKE, 2_000, 1_800, 2_600, 90, 0.0061),
        _row(AgentName.ENRICHMENT, 6_000, 5_900, 3_900, 700, 0.0148),
        _skipped_row(AgentName.RECOMMENDATION),
    ]


def _two_cases_rows():
    """Case A: intake 2 s and enrichment 6 s; case B: intake 4 s, enrichment skipped."""
    case_a = [
        _row(AgentName.INTAKE, 2_000, 1_800, 2_000, 100, 0.006),
        _row(AgentName.ENRICHMENT, 6_000, 5_000, 4_000, 600, 0.014),
    ]
    case_b = [
        _row(AgentName.INTAKE, 4_000, 3_000, 1_000, 200, 0.004),
        _skipped_row(AgentName.ENRICHMENT),
    ]
    return [case_a, case_b]


def _attempt(attempt, status, started_s, tokens, cost_usd, error_type=None):
    """A risk scoring attempt started started_s after the fixed time, 1 s long."""
    input_tokens = None
    output_tokens = None
    if tokens is not None:
        input_tokens = tokens[0]
        output_tokens = tokens[1]
    return TraceRow(
        agent=AgentName.RISK_SCORING,
        attempt=attempt,
        status=status,
        started_at=FIXED_TIME + timedelta(seconds=started_s),
        duration_ms=1_000,
        deployment="claude-sonnet-5",
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost_usd,
        llm_duration_ms=None,
        error_type=error_type,
        retryable=None,
    )


def _retried_case_rows():
    """Intake once; risk scoring times out at 10 s, breaks the schema at 13 s
    (billed $0.0022), then succeeds at 17 s ($0.03)."""
    return [
        _row(AgentName.INTAKE, 2_000, 1_800, 2_600, 90, 0.0061),
        _attempt(1, "failed", 10, None, None, "timeout"),
        _attempt(2, "failed", 13, [900, 40], 0.0022, "output_invalid"),
        _attempt(3, "succeeded", 17, [4_400, 900], 0.03),
    ]


def _agent_row(rows, agent):
    """Return the report row of one agent."""
    for row in rows:
        if row.agent == agent:
            return row
    raise KeyError(agent)


def _summary():
    """Three cases: 10 s, 20 s and 30 s, costing $0.10, $0.20 and $0.30.

    The first two start together, the third 60 s later, so the batch spans 90 s.
    """
    cases = [_case("C-1", 0, 10), _case("C-2", 0, 20), _case("C-3", 60, 30)]
    case_rows = []
    costs = [0.1, 0.2, 0.3]
    for index in range(3):
        row = case_cost_row(cases[index], [])
        case_rows.append(row.model_copy(update={"cost_usd": costs[index]}))
    return cost_summary(cases, case_rows)


# ---------- nearest_rank ----------


def test_nearest_rank_p95_of_twenty_values_is_the_nineteenth():
    values = list(range(1, 21))

    assert nearest_rank(values, 95) == 19


def test_nearest_rank_p50_of_twenty_values_is_the_tenth():
    values = list(range(1, 21))

    assert nearest_rank(values, 50) == 10


def test_nearest_rank_p95_of_thirteen_values_is_the_largest():
    values = list(range(1, 14))

    assert nearest_rank(values, 95) == 13


def test_nearest_rank_does_not_need_sorted_values():
    assert nearest_rank([30, 10, 20], 50) == 20


def test_nearest_rank_no_values_raises_value_error():
    with pytest.raises(ValueError):
        nearest_rank([], 95)


# ---------- case_cost_row ----------


def test_case_cost_row_wall_time_is_submit_to_decision():
    row = case_cost_row(_case(wall_s=24), _one_case_rows())

    assert row.wall_ms == 24_000


def test_case_cost_row_agent_time_adds_up_the_attempts():
    row = case_cost_row(_case(), _one_case_rows())

    assert row.agent_ms == 8_000


def test_case_cost_row_llm_time_adds_up_the_model_calls():
    row = case_cost_row(_case(), _one_case_rows())

    assert row.llm_ms == 7_700


def test_case_cost_row_counts_the_llm_calls():
    row = case_cost_row(_case(), _one_case_rows())

    assert row.llm_calls == 2


def test_case_cost_row_adds_up_the_tokens():
    row = case_cost_row(_case(), _one_case_rows())

    assert [row.input_tokens, row.output_tokens] == [6_500, 790]


def test_case_cost_row_adds_up_the_cost():
    row = case_cost_row(_case(), _one_case_rows())

    assert row.cost_usd == pytest.approx(0.0209)


def test_case_cost_row_attempt_without_a_model_call_counts_time_but_no_call():
    rows = [_no_call_row(AgentName.INTAKE, 300)]

    row = case_cost_row(_case(), rows)

    assert [row.agent_ms, row.llm_calls] == [300, 0]


def test_case_cost_row_takes_the_outcome_from_the_case():
    row = case_cost_row(_case(), _one_case_rows())

    assert row.outcome == Outcome.APPROVE


def test_case_cost_row_counts_the_attempts_beyond_each_agents_first():
    row = case_cost_row(_case(), _retried_case_rows())

    assert row.retries == 2


def test_case_cost_row_retry_overhead_runs_from_first_to_last_attempt_start():
    row = case_cost_row(_case(), _retried_case_rows())

    assert row.retry_overhead_ms == 7_000


def test_case_cost_row_retry_cost_adds_up_the_attempts_before_the_last():
    row = case_cost_row(_case(), _retried_case_rows())

    assert row.retry_cost_usd == pytest.approx(0.0022)


def test_case_cost_row_counts_failed_attempts_with_unknown_tokens():
    row = case_cost_row(_case(), _retried_case_rows())

    assert row.unknown_token_attempts == 1


def test_case_cost_row_failure_before_any_call_is_not_unknown_tokens():
    # A contract error while re-reading an earlier slot never reached the model.
    rows = [_attempt(1, "failed", 10, None, None, "contract")]

    row = case_cost_row(_case(), rows)

    assert row.unknown_token_attempts == 0


def test_case_cost_row_without_retries_has_no_retry_overhead():
    row = case_cost_row(_case(), _one_case_rows())

    assert [row.retries, row.retry_overhead_ms, row.retry_cost_usd] == [0, 0, 0.0]


# ---------- agent_cost_rows ----------


def test_agent_cost_rows_list_the_agents_that_ran_in_pipeline_order():
    rows = agent_cost_rows(_two_cases_rows())

    agents = []
    for row in rows:
        agents.append(row.agent)
    assert agents == [AgentName.INTAKE, AgentName.ENRICHMENT]


def test_agent_cost_rows_count_each_attempt_of_the_agent():
    rows = agent_cost_rows(_two_cases_rows())

    assert _agent_row(rows, AgentName.INTAKE).attempts == 2


def test_agent_cost_rows_leave_skipped_rows_out():
    rows = agent_cost_rows(_two_cases_rows())

    assert _agent_row(rows, AgentName.ENRICHMENT).attempts == 1


def test_agent_cost_rows_mean_duration():
    rows = agent_cost_rows(_two_cases_rows())

    assert _agent_row(rows, AgentName.INTAKE).mean_ms == 3_000


def test_agent_cost_rows_p95_duration():
    rows = agent_cost_rows(_two_cases_rows())

    assert _agent_row(rows, AgentName.INTAKE).p95_ms == 4_000


def test_agent_cost_rows_mean_llm_time():
    rows = agent_cost_rows(_two_cases_rows())

    assert _agent_row(rows, AgentName.INTAKE).mean_llm_ms == 2_400


def test_agent_cost_rows_add_up_the_tokens():
    rows = agent_cost_rows(_two_cases_rows())

    intake = _agent_row(rows, AgentName.INTAKE)
    assert [intake.input_tokens, intake.output_tokens] == [3_000, 300]


def test_agent_cost_rows_cost_share_is_the_part_of_all_agents_cost():
    rows = agent_cost_rows(_two_cases_rows())

    # Intake $0.010 of $0.024 in total.
    assert _agent_row(rows, AgentName.INTAKE).cost_share == pytest.approx(0.010 / 0.024)


# ---------- cost_summary ----------


def test_cost_summary_counts_the_cases():
    assert _summary().cases == 3


def test_cost_summary_mean_wall_time():
    assert _summary().mean_wall_ms == 20_000


def test_cost_summary_p95_wall_time():
    assert _summary().p95_wall_ms == 30_000


def test_cost_summary_total_cost():
    assert _summary().total_cost_usd == pytest.approx(0.6)


def test_cost_summary_mean_cost():
    assert _summary().mean_cost_usd == pytest.approx(0.2)


def test_cost_summary_p95_cost():
    assert _summary().p95_cost_usd == pytest.approx(0.3)


def test_cost_summary_cases_per_hour_spans_first_submit_to_last_decision():
    # 3 cases in 90 s is 120 an hour.
    assert _summary().cases_per_hour == pytest.approx(120)


def test_cost_summary_no_cases_raises_value_error():
    with pytest.raises(ValueError):
        cost_summary([], [])
