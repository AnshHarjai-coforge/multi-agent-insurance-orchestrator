import logging
from datetime import timedelta

import pytest

from src.llm.errors import NonRetryableError, RetryableError
from src.observability.recorder import TraceRecorder
from src.schemas.common import AgentName
from src.schemas.trace import EventType
from src.storage.case_store import CaseStore
from tests.helpers import (
    FIXED_TIME,
    FixedClock,
    make_case_record,
    make_llm_result,
    make_settings,
)

RECEIVED = {"application_raw": {"applicant": {"first_name": "Jordan"}}}
PRODUCED = {"intake": {"processability": "FULL"}}


def _recorder(tmp_path, times=None):
    """Return a recorder for case C-1 on a fresh store, with a fixed clock."""
    store = CaseStore(tmp_path / "underwriting.sqlite")
    store.create_case(make_case_record("C-1", llm_mode="foundry"))
    if times is None:
        times = [FIXED_TIME] * 10
    return TraceRecorder(store, "C-1", make_settings(), FixedClock(times))


def _only_event(recorder):
    """Return the one event the recorder has stored for its case."""
    return recorder.store.load_events("C-1")[0]


def _seqs(recorder):
    """Return the seq numbers of every stored event, in order."""
    seqs = []
    for event in recorder.store.load_events("C-1"):
        seqs.append(event.seq)
    return seqs


# ---------- ordering ----------


def test_recorder_numbers_events_from_one_in_the_order_they_happen(tmp_path):
    recorder = _recorder(tmp_path)

    recorder.case_submitted()
    recorder.attempt_started(AgentName.INTAKE, 1, RECEIVED)
    recorder.attempt_succeeded(AgentName.INTAKE, 1, PRODUCED, None)

    assert _seqs(recorder) == [1, 2, 3]


def test_recorder_stamps_each_event_with_the_clock_time(tmp_path):
    later = FIXED_TIME + timedelta(seconds=2)
    recorder = _recorder(tmp_path, [FIXED_TIME, later])
    recorder.attempt_started(AgentName.INTAKE, 1, RECEIVED)

    recorder.attempt_succeeded(AgentName.INTAKE, 1, PRODUCED, None)

    assert recorder.store.load_events("C-1")[1].ts == later


# ---------- case submitted ----------


def test_recorder_case_submitted_stores_a_case_submitted_event(tmp_path):
    recorder = _recorder(tmp_path)

    recorder.case_submitted()

    assert _only_event(recorder).type == EventType.CASE_SUBMITTED


# ---------- attempt started ----------


def test_recorder_attempt_started_records_what_the_agent_received(tmp_path):
    recorder = _recorder(tmp_path)

    recorder.attempt_started(AgentName.INTAKE, 1, RECEIVED)

    assert _only_event(recorder).payload["received"] == RECEIVED


def test_recorder_attempt_started_records_the_agent_and_attempt(tmp_path):
    recorder = _recorder(tmp_path)

    recorder.attempt_started(AgentName.ENRICHMENT, 2, RECEIVED)

    event = _only_event(recorder)
    assert [event.agent, event.attempt] == [AgentName.ENRICHMENT, 2]


# ---------- attempt succeeded ----------


def test_recorder_attempt_succeeded_records_what_the_agent_produced(tmp_path):
    recorder = _recorder(tmp_path)

    recorder.attempt_succeeded(AgentName.INTAKE, 1, PRODUCED, make_llm_result())

    assert _only_event(recorder).payload["produced"] == PRODUCED


def test_recorder_attempt_succeeded_records_the_llm_call_tokens(tmp_path):
    recorder = _recorder(tmp_path)

    recorder.attempt_succeeded(AgentName.INTAKE, 1, PRODUCED, make_llm_result())

    payload = _only_event(recorder).payload
    assert [payload["input_tokens"], payload["output_tokens"]] == [1_000, 200]


def test_recorder_attempt_succeeded_records_the_deployment_that_answered(tmp_path):
    recorder = _recorder(tmp_path)
    call = make_llm_result(deployment="claude-sonnet-5")

    recorder.attempt_succeeded(AgentName.INTAKE, 1, PRODUCED, call)

    assert _only_event(recorder).payload["deployment"] == "claude-sonnet-5"


def test_recorder_attempt_succeeded_records_the_call_cost(tmp_path):
    recorder = _recorder(tmp_path)
    call = make_llm_result("claude-opus-5", input_tokens=1_000, output_tokens=200)

    recorder.attempt_succeeded(AgentName.INTAKE, 1, PRODUCED, call)

    assert _only_event(recorder).payload["cost_usd"] == pytest.approx(0.01)


def test_recorder_attempt_succeeded_records_the_llm_call_duration(tmp_path):
    recorder = _recorder(tmp_path)

    recorder.attempt_succeeded(AgentName.INTAKE, 1, PRODUCED, make_llm_result())

    assert _only_event(recorder).payload["llm_duration_ms"] == 1_500


def test_recorder_attempt_succeeded_without_an_llm_call_has_no_cost(tmp_path):
    recorder = _recorder(tmp_path)

    recorder.attempt_succeeded(AgentName.INTAKE, 1, PRODUCED, None)

    assert "cost_usd" not in _only_event(recorder).payload


# ---------- attempt failed ----------


def test_recorder_attempt_failed_records_the_error_type(tmp_path):
    recorder = _recorder(tmp_path)
    error = RetryableError("timeout", "simulated timeout")

    recorder.attempt_failed(AgentName.INTAKE, 1, "claude-sonnet-5", error)

    assert _only_event(recorder).payload["error_type"] == "timeout"


def test_recorder_attempt_failed_records_whether_it_may_be_retried(tmp_path):
    recorder = _recorder(tmp_path)
    error = NonRetryableError("configuration", "bad deployment name")

    recorder.attempt_failed(AgentName.INTAKE, 1, "claude-sonnet-5", error)

    assert _only_event(recorder).payload["retryable"] is False


def test_recorder_attempt_failed_records_the_deployment_it_called(tmp_path):
    recorder = _recorder(tmp_path)
    error = RetryableError("timeout", "simulated timeout")

    recorder.attempt_failed(AgentName.INTAKE, 3, "claude-opus-5", error)

    assert _only_event(recorder).payload["deployment"] == "claude-opus-5"


def test_recorder_attempt_failed_with_unknown_tokens_has_no_cost(tmp_path):
    recorder = _recorder(tmp_path)
    error = RetryableError("timeout", "simulated timeout", None, None)

    recorder.attempt_failed(AgentName.INTAKE, 1, "claude-opus-5", error)

    assert _only_event(recorder).payload["cost_usd"] is None


def test_recorder_attempt_failed_with_billed_tokens_records_their_cost(tmp_path):
    recorder = _recorder(tmp_path)
    error = RetryableError("output_invalid", "cut off", 1_000, 200)

    recorder.attempt_failed(AgentName.INTAKE, 1, "claude-opus-5", error)

    assert _only_event(recorder).payload["cost_usd"] == pytest.approx(0.01)


def test_recorder_attempt_failed_with_a_non_llm_error_records_unexpected(tmp_path):
    recorder = _recorder(tmp_path)

    recorder.attempt_failed(AgentName.INTAKE, 1, "claude-sonnet-5", KeyError("x"))

    assert _only_event(recorder).payload["error_type"] == "unexpected"


# ---------- logging ----------


def test_recorder_log_lines_hold_no_case_data(tmp_path, caplog):
    recorder = _recorder(tmp_path)
    caplog.set_level(logging.INFO)

    recorder.attempt_started(AgentName.INTAKE, 1, RECEIVED)

    assert "Jordan" not in caplog.text


def test_recorder_logs_one_line_per_event(tmp_path, caplog):
    recorder = _recorder(tmp_path)
    caplog.set_level(logging.INFO)

    recorder.case_submitted()
    recorder.attempt_started(AgentName.INTAKE, 1, RECEIVED)

    assert len(caplog.records) == 2
