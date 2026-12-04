import logging

from langgraph.errors import NodeError
from langgraph.runtime import Runtime

from src.llm.errors import (
    LLMRefusalError,
    NonRetryableError,
    RetryableError,
    is_retryable,
)
from src.orchestration.failure import (
    escalate_on_agent_failure,
    escalation_reason,
    retry_policy,
)
from src.orchestration.nodes import ESCALATE
from src.schemas.common import AgentName
from src.schemas.recommendation import ReasonCode
from tests.helpers import make_run_context, make_settings

TIMEOUT = RetryableError("timeout", "the call timed out")


def _handle(tmp_path, error, attempts=3):
    """Run the error handler for risk scoring after `attempts` started attempts."""
    context = make_run_context(tmp_path)
    for attempt in range(1, attempts + 1):
        context.recorder.attempt_started(AgentName.RISK_SCORING, attempt, {})
    node_error = NodeError(node=AgentName.RISK_SCORING, error=error)
    return escalate_on_agent_failure({}, node_error, Runtime(context=context))


# ---------- retry_policy ----------


def test_retry_policy_max_attempts_comes_from_settings():
    policy = retry_policy(make_settings(max_attempts=5))

    assert policy.max_attempts == 5


def test_retry_policy_first_wait_comes_from_settings():
    policy = retry_policy(make_settings(retry_initial_seconds=1.5))

    assert policy.initial_interval == 1.5


def test_retry_policy_backoff_factor_comes_from_settings():
    policy = retry_policy(make_settings(retry_backoff_factor=3.0))

    assert policy.backoff_factor == 3.0


def test_retry_policy_longest_wait_comes_from_settings():
    policy = retry_policy(make_settings(retry_max_seconds=7.0))

    assert policy.max_interval == 7.0


def test_retry_policy_jitter_comes_from_settings():
    policy = retry_policy(make_settings(retry_jitter=True))

    assert policy.jitter is True


def test_retry_policy_retries_only_what_is_retryable_says():
    policy = retry_policy(make_settings())

    assert policy.retry_on is is_retryable


# ---------- escalation_reason ----------


def test_escalation_reason_refusal_is_model_refusal():
    reason = escalation_reason(LLMRefusalError("declined"))

    assert reason == ReasonCode.MODEL_REFUSAL


def test_escalation_reason_timeout_is_pipeline_failure():
    reason = escalation_reason(TIMEOUT)

    assert reason == ReasonCode.PIPELINE_FAILURE


def test_escalation_reason_configuration_error_is_pipeline_failure():
    reason = escalation_reason(NonRetryableError("configuration", "bad key"))

    assert reason == ReasonCode.PIPELINE_FAILURE


def test_escalation_reason_bug_in_our_code_is_pipeline_failure():
    reason = escalation_reason(KeyError("intake"))

    assert reason == ReasonCode.PIPELINE_FAILURE


# ---------- escalate_on_agent_failure ----------


def test_escalate_on_agent_failure_goes_to_escalate(tmp_path):
    command = _handle(tmp_path, TIMEOUT)

    assert command.goto == ESCALATE


def test_escalate_on_agent_failure_writes_agent_error_type_and_attempts(tmp_path):
    command = _handle(tmp_path, TIMEOUT)

    assert command.update == {
        "escalation": {
            "reason_code": "PIPELINE_FAILURE",
            "failed_agent": "risk_scoring",
            "error_type": "timeout",
            "attempts": 3,
        }
    }


def test_escalate_on_agent_failure_after_one_refusal_records_one_attempt(tmp_path):
    command = _handle(tmp_path, LLMRefusalError("declined"), attempts=1)

    assert command.update["escalation"]["attempts"] == 1


def _error_records(caplog):
    """Return the ERROR log records."""
    records = []
    for record in caplog.records:
        if record.levelno == logging.ERROR:
            records.append(record)
    return records


def test_escalate_on_agent_failure_bug_in_our_code_logs_its_traceback(tmp_path, caplog):
    _handle(tmp_path, KeyError("intake"), attempts=1)

    assert _error_records(caplog)[0].exc_info is not None


def test_escalate_on_agent_failure_configuration_error_logs_a_fix_hint(
    tmp_path, caplog
):
    _handle(tmp_path, NonRetryableError("configuration", "bad key"), attempts=1)

    assert "ANTHROPIC_FOUNDRY_API_KEY" in _error_records(caplog)[0].getMessage()


def test_escalate_on_agent_failure_contract_error_logs_an_error(tmp_path, caplog):
    _handle(tmp_path, NonRetryableError("contract", "1 validation error"), attempts=1)

    assert len(_error_records(caplog)) == 1


def test_escalate_on_agent_failure_timeout_logs_no_error(tmp_path, caplog):
    _handle(tmp_path, TIMEOUT)

    assert _error_records(caplog) == []
