import logging
from datetime import timedelta

import pytest

from src.llm.errors import NonRetryableError, RetryableError
from src.observability.recorder import TraceRecorder
from src.schemas.common import AgentName
from src.schemas.trace import EventType
from tests.helpers import (
    FIXED_TIME,
    FixedClock,
    make_llm_result,
    make_settings,
)

RECEIVED = {"application_raw": {"applicant": {"first_name": "Jordan"}}}
PRODUCED = {"intake": {"processability": "FULL"}}
ESCALATION = {"reason_code": "INVALID_APPLICATION"}
DECISION = {
    "outcome": "REFER",
    "reason_codes": ["INVALID_APPLICATION"],
    "policy_version": "2026.1",
}


def _recorder(events, times=None):
    """Return a recorder for case C-1 that saves its events into the given list."""
    if times is None:
        times = [FIXED_TIME] * 10
    return TraceRecorder(events.append, "C-1", make_settings(), FixedClock(times))


def _seqs(events):
    """Return the seq numbers of the saved events, in order."""
    seqs = []
    for event in events:
        seqs.append(event.seq)
    return seqs


# ---------- ordering ----------


def test_recorder_numbers_events_from_one_in_the_order_they_happen():
    events = []
    recorder = _recorder(events)

    recorder.case_submitted()
    recorder.attempt_started(AgentName.INTAKE, 1, RECEIVED)
    recorder.attempt_succeeded(AgentName.INTAKE, 1, PRODUCED, None)

    assert _seqs(events) == [1, 2, 3]


def test_recorder_stamps_each_event_with_the_clock_time():
    later = FIXED_TIME + timedelta(seconds=2)
    events = []
    recorder = _recorder(events, [FIXED_TIME, later])
    recorder.attempt_started(AgentName.INTAKE, 1, RECEIVED)

    recorder.attempt_succeeded(AgentName.INTAKE, 1, PRODUCED, None)

    assert events[1].ts == later


# ---------- case submitted ----------


def test_recorder_case_submitted_saves_a_case_submitted_event():
    events = []
    recorder = _recorder(events)

    recorder.case_submitted()

    assert events[0].type == EventType.CASE_SUBMITTED


# ---------- agent skipped, case escalated, case decided ----------


def test_recorder_agent_skipped_saves_an_agent_skipped_event():
    events = []
    recorder = _recorder(events)

    recorder.agent_skipped(AgentName.ENRICHMENT)

    assert events[0].type == EventType.AGENT_SKIPPED


def test_recorder_agent_skipped_names_the_agent():
    events = []
    recorder = _recorder(events)

    recorder.agent_skipped(AgentName.ENRICHMENT)

    assert events[0].agent == AgentName.ENRICHMENT


def test_recorder_agent_skipped_has_no_attempt():
    events = []
    recorder = _recorder(events)

    recorder.agent_skipped(AgentName.ENRICHMENT)

    assert events[0].attempt is None


def test_recorder_case_escalated_saves_a_case_escalated_event():
    events = []
    recorder = _recorder(events)

    recorder.case_escalated(ESCALATION)

    assert events[0].type == EventType.CASE_ESCALATED


def test_recorder_case_escalated_records_the_escalation():
    events = []
    recorder = _recorder(events)

    recorder.case_escalated(ESCALATION)

    assert events[0].payload == {"escalation": ESCALATION}


def test_recorder_case_decided_saves_a_case_decided_event():
    events = []
    recorder = _recorder(events)

    recorder.case_decided(DECISION)

    assert events[0].type == EventType.CASE_DECIDED


def test_recorder_case_decided_records_the_decision():
    events = []
    recorder = _recorder(events)

    recorder.case_decided(DECISION)

    assert events[0].payload == {"system_decision": DECISION}


def test_recorder_case_decided_is_not_tied_to_an_agent():
    events = []
    recorder = _recorder(events)

    recorder.case_decided(DECISION)

    assert events[0].agent is None


# ---------- attempt started ----------


def test_recorder_attempt_started_records_what_the_agent_received():
    events = []
    recorder = _recorder(events)

    recorder.attempt_started(AgentName.INTAKE, 1, RECEIVED)

    assert events[0].payload["received"] == RECEIVED


def test_recorder_attempt_started_records_the_agent_and_attempt():
    events = []
    recorder = _recorder(events)

    recorder.attempt_started(AgentName.ENRICHMENT, 2, RECEIVED)

    event = events[0]
    assert [event.agent, event.attempt] == [AgentName.ENRICHMENT, 2]


# ---------- attempt succeeded ----------


def test_recorder_attempt_succeeded_records_what_the_agent_produced():
    events = []
    recorder = _recorder(events)

    recorder.attempt_succeeded(AgentName.INTAKE, 1, PRODUCED, make_llm_result())

    assert events[0].payload["produced"] == PRODUCED


def test_recorder_attempt_succeeded_records_the_models_answer():
    events = []
    recorder = _recorder(events)

    recorder.attempt_succeeded(AgentName.INTAKE, 1, PRODUCED, make_llm_result())

    assert events[0].payload["llm_output"] == {
        "summary": "Clean record.",
        "flagged": False,
    }


def test_recorder_attempt_succeeded_records_the_llm_call_tokens():
    events = []
    recorder = _recorder(events)

    recorder.attempt_succeeded(AgentName.INTAKE, 1, PRODUCED, make_llm_result())

    payload = events[0].payload
    assert [payload["input_tokens"], payload["output_tokens"]] == [1_000, 200]


def test_recorder_attempt_succeeded_records_the_deployment_that_answered():
    events = []
    recorder = _recorder(events)
    call = make_llm_result(deployment="claude-sonnet-5")

    recorder.attempt_succeeded(AgentName.INTAKE, 1, PRODUCED, call)

    assert events[0].payload["deployment"] == "claude-sonnet-5"


def test_recorder_attempt_succeeded_records_the_call_cost():
    events = []
    recorder = _recorder(events)
    call = make_llm_result("claude-opus-5", input_tokens=1_000, output_tokens=200)

    recorder.attempt_succeeded(AgentName.INTAKE, 1, PRODUCED, call)

    assert events[0].payload["cost_usd"] == pytest.approx(0.01)


def test_recorder_attempt_succeeded_records_the_llm_call_duration():
    events = []
    recorder = _recorder(events)

    recorder.attempt_succeeded(AgentName.INTAKE, 1, PRODUCED, make_llm_result())

    assert events[0].payload["llm_duration_ms"] == 1_500


def test_recorder_attempt_succeeded_without_an_llm_call_has_no_cost():
    events = []
    recorder = _recorder(events)

    recorder.attempt_succeeded(AgentName.INTAKE, 1, PRODUCED, None)

    assert "cost_usd" not in events[0].payload


# ---------- attempt failed ----------


def test_recorder_attempt_failed_records_the_error_type():
    events = []
    recorder = _recorder(events)
    error = RetryableError("timeout", "simulated timeout")

    recorder.attempt_failed(AgentName.INTAKE, 1, "claude-sonnet-5", error, None)

    assert events[0].payload["error_type"] == "timeout"


def test_recorder_attempt_failed_records_whether_it_may_be_retried():
    events = []
    recorder = _recorder(events)
    error = NonRetryableError("configuration", "bad deployment name")

    recorder.attempt_failed(AgentName.INTAKE, 1, "claude-sonnet-5", error, None)

    assert events[0].payload["retryable"] is False


def test_recorder_attempt_failed_records_the_deployment_it_called():
    events = []
    recorder = _recorder(events)
    error = RetryableError("timeout", "simulated timeout")

    recorder.attempt_failed(AgentName.INTAKE, 3, "claude-opus-5", error, None)

    assert events[0].payload["deployment"] == "claude-opus-5"


def test_recorder_attempt_failed_with_unknown_tokens_has_no_cost():
    events = []
    recorder = _recorder(events)
    error = RetryableError("timeout", "simulated timeout", None, None)

    recorder.attempt_failed(AgentName.INTAKE, 1, "claude-opus-5", error, None)

    assert events[0].payload["cost_usd"] is None


def test_recorder_attempt_failed_with_billed_tokens_records_their_cost():
    events = []
    recorder = _recorder(events)
    error = RetryableError("output_invalid", "cut off", 1_000, 200)

    recorder.attempt_failed(AgentName.INTAKE, 1, "claude-opus-5", error, None)

    assert events[0].payload["cost_usd"] == pytest.approx(0.01)


def test_recorder_attempt_failed_with_a_non_llm_error_records_unexpected():
    events = []
    recorder = _recorder(events)

    recorder.attempt_failed(AgentName.INTAKE, 1, "claude-sonnet-5", KeyError("x"), None)

    assert events[0].payload["error_type"] == "unexpected"


def test_recorder_attempt_failed_after_a_billed_call_records_its_tokens():
    # The call succeeded and was billed; a later step of the attempt failed.
    events = []
    recorder = _recorder(events)
    call = make_llm_result("claude-opus-5", input_tokens=1_000, output_tokens=200)

    recorder.attempt_failed(AgentName.INTAKE, 1, "claude-opus-5", KeyError("x"), call)

    payload = events[0].payload
    assert [payload["input_tokens"], payload["output_tokens"]] == [1_000, 200]


def test_recorder_attempt_failed_after_a_billed_call_records_its_cost():
    events = []
    recorder = _recorder(events)
    call = make_llm_result("claude-opus-5", input_tokens=1_000, output_tokens=200)

    recorder.attempt_failed(AgentName.INTAKE, 1, "claude-opus-5", KeyError("x"), call)

    assert events[0].payload["cost_usd"] == pytest.approx(0.01)


# ---------- logging ----------


def test_recorder_log_lines_hold_no_case_data(caplog):
    events = []
    recorder = _recorder(events)
    caplog.set_level(logging.INFO)

    recorder.attempt_started(AgentName.INTAKE, 1, RECEIVED)

    assert "Jordan" not in caplog.text


def test_recorder_logs_one_line_per_event(caplog):
    events = []
    recorder = _recorder(events)
    caplog.set_level(logging.INFO)

    recorder.case_submitted()
    recorder.attempt_started(AgentName.INTAKE, 1, RECEIVED)

    assert len(caplog.records) == 2


# ---------- last attempt ----------


def test_recorder_last_attempt_is_the_agents_latest_started_attempt():
    recorder = _recorder([])
    recorder.attempt_started(AgentName.RISK_SCORING, 1, RECEIVED)
    recorder.attempt_started(AgentName.RISK_SCORING, 2, RECEIVED)
    recorder.attempt_started(AgentName.RECOMMENDATION, 1, RECEIVED)

    attempt = recorder.last_attempt(AgentName.RISK_SCORING)

    assert attempt == 2


def test_recorder_last_attempt_of_an_agent_that_never_started_raises_key_error():
    recorder = _recorder([])
    recorder.attempt_started(AgentName.INTAKE, 1, RECEIVED)

    with pytest.raises(KeyError):
        recorder.last_attempt(AgentName.ENRICHMENT)


# ---------- listener ----------


def test_recorder_with_a_listener_passes_it_each_event():
    heard = []
    recorder = TraceRecorder(
        [].append, "C-1", make_settings(), FixedClock([FIXED_TIME] * 3), heard.append
    )

    recorder.case_submitted()
    recorder.attempt_started(AgentName.INTAKE, 1, RECEIVED)

    assert _seqs(heard) == [1, 2]


def test_recorder_listener_hears_an_event_only_after_it_is_saved():
    saved = []
    saved_counts = []

    def listener(event):
        saved_counts.append(len(saved))

    recorder = TraceRecorder(
        saved.append, "C-1", make_settings(), FixedClock([FIXED_TIME]), listener
    )

    recorder.case_submitted()

    assert saved_counts == [1]


def _broken_listener(event):
    """A listener that fails the way a drawing error in the app would."""
    raise ValueError("cannot draw Jordan's strip")


def _recorder_with_broken_listener(saved):
    """Return a recorder whose listener raises on every event."""
    return TraceRecorder(
        saved.append,
        "C-1",
        make_settings(),
        FixedClock([FIXED_TIME] * 3),
        _broken_listener,
    )


def test_recorder_listener_that_raises_does_not_stop_the_recording():
    saved = []
    recorder = _recorder_with_broken_listener(saved)

    recorder.case_submitted()
    recorder.attempt_started(AgentName.INTAKE, 1, RECEIVED)

    assert _seqs(saved) == [1, 2]


def test_recorder_listener_that_raises_is_logged_with_its_error_type(caplog):
    recorder = _recorder_with_broken_listener([])
    caplog.set_level(logging.INFO)

    recorder.case_submitted()

    assert "ValueError" in caplog.text


def test_recorder_listener_that_raises_logs_no_case_data(caplog):
    recorder = _recorder_with_broken_listener([])
    caplog.set_level(logging.INFO)

    recorder.case_submitted()

    assert "Jordan" not in caplog.text
