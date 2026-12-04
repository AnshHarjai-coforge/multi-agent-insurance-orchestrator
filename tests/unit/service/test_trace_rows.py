from datetime import timedelta

from src.schemas.common import AgentName
from src.schemas.trace import CaseEvent, EventType, TraceRow
from src.service.case_service import trace_rows
from tests.helpers import FIXED_TIME

LLM_CALL = {
    "deployment": "claude-sonnet-5",
    "input_tokens": 2_600,
    "output_tokens": 90,
    "cost_usd": 0.0061,
    "llm_duration_ms": 1_800,
}
TIMEOUT = {
    "error_type": "timeout",
    "retryable": True,
    "deployment": "claude-sonnet-5",
    "input_tokens": None,
    "output_tokens": None,
    "cost_usd": None,
}

# Recommendation never ran, because the case escalated before it.
SKIPPED = CaseEvent(
    case_id="C-1",
    seq=1,
    type=EventType.AGENT_SKIPPED,
    agent=AgentName.RECOMMENDATION,
    attempt=None,
    ts=FIXED_TIME,
    payload={},
)


def _event(seq, event_type, seconds=0, payload=None, agent=AgentName.INTAKE):
    """Return an intake attempt-1 event, seconds after the fixed time."""
    if payload is None:
        payload = {}
    return CaseEvent(
        case_id="C-1",
        seq=seq,
        type=event_type,
        agent=agent,
        attempt=1,
        ts=FIXED_TIME + timedelta(seconds=seconds),
        payload=payload,
    )


def _succeeded_attempt():
    """Return the start and success events of an intake attempt that took 2 s."""
    return [
        _event(1, EventType.ATTEMPT_STARTED),
        _event(2, EventType.ATTEMPT_SUCCEEDED, 2, LLM_CALL),
    ]


# ---------- trace_rows ----------


def test_trace_rows_join_a_start_and_its_finish_into_one_row():
    rows = trace_rows(_succeeded_attempt())

    assert len(rows) == 1


def test_trace_rows_duration_is_the_gap_between_start_and_finish():
    rows = trace_rows(_succeeded_attempt())

    assert rows[0].duration_ms == 2_000


def test_trace_rows_success_has_succeeded_status():
    rows = trace_rows(_succeeded_attempt())

    assert rows[0].status == "succeeded"


def test_trace_rows_success_takes_the_model_call_time_from_its_payload():
    rows = trace_rows(_succeeded_attempt())

    assert rows[0].llm_duration_ms == 1_800


def test_trace_rows_success_takes_tokens_from_its_payload():
    rows = trace_rows(_succeeded_attempt())

    assert [rows[0].input_tokens, rows[0].output_tokens] == [2_600, 90]


def test_trace_rows_success_takes_the_cost_from_its_payload():
    rows = trace_rows(_succeeded_attempt())

    assert rows[0].cost_usd == 0.0061


def test_trace_rows_success_without_an_llm_call_has_no_tokens():
    events = [
        _event(1, EventType.ATTEMPT_STARTED),
        _event(2, EventType.ATTEMPT_SUCCEEDED, 0, {"produced": {}}),
    ]

    rows = trace_rows(events)

    assert rows[0].input_tokens is None


def test_trace_rows_failure_records_its_error_type():
    events = [
        _event(1, EventType.ATTEMPT_STARTED),
        _event(2, EventType.ATTEMPT_FAILED, 90, TIMEOUT),
    ]

    rows = trace_rows(events)

    assert [rows[0].status, rows[0].error_type] == ["failed", "timeout"]


def test_trace_rows_failure_records_whether_it_can_be_retried():
    events = [
        _event(1, EventType.ATTEMPT_STARTED),
        _event(2, EventType.ATTEMPT_FAILED, 90, TIMEOUT),
    ]

    rows = trace_rows(events)

    assert rows[0].retryable is True


def test_trace_rows_start_without_a_finish_is_unfinished():
    rows = trace_rows([_event(1, EventType.ATTEMPT_STARTED)])

    assert [rows[0].status, rows[0].duration_ms] == ["unfinished", None]


def test_trace_rows_leave_out_case_events():
    submitted = CaseEvent(
        case_id="C-1",
        seq=1,
        type=EventType.CASE_SUBMITTED,
        agent=None,
        attempt=None,
        ts=FIXED_TIME,
        payload={},
    )

    rows = trace_rows([submitted])

    assert rows == []


def test_trace_rows_give_a_skipped_agent_one_skipped_row_with_no_attempt():
    rows = trace_rows([SKIPPED])

    assert rows == [
        TraceRow(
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
    ]


def test_trace_rows_keep_the_order_agents_ran_in():
    events = _succeeded_attempt() + [
        _event(3, EventType.ATTEMPT_STARTED, 2, agent=AgentName.ENRICHMENT),
        _event(4, EventType.ATTEMPT_SUCCEEDED, 9, LLM_CALL, AgentName.ENRICHMENT),
    ]

    rows = trace_rows(events)

    assert [rows[0].agent, rows[1].agent] == [AgentName.INTAKE, AgentName.ENRICHMENT]
