import pytest

from src.llm.errors import RetryableError
from src.llm.fake import FakeLLMClient
from src.llm.faults import FaultInjectingLLMClient, parse_fault_flag
from src.schemas.common import AgentName
from src.schemas.scenario import FaultPlan
from tests.helpers import SampleOutput

ANSWER = {"summary": "Score driven by one accident.", "flagged": False}


def _inner_client():
    """Return a fake client that answers for intake and risk scoring."""
    return FakeLLMClient({AgentName.INTAKE: ANSWER, AgentName.RISK_SCORING: ANSWER})


class _ExplodingClient:
    """An inner client that must never be reached."""

    def complete(self, agent, deployment, effort, system, user, output_type):
        raise AssertionError("a simulated timeout must not reach the inner client")


def _complete(client, agent=AgentName.RISK_SCORING):
    """Call the client the way an agent would, with fixed prompt values."""
    return client.complete(
        agent=agent,
        deployment="claude-sonnet-5",
        effort="medium",
        system="You are the risk scoring agent.",
        user="Explain the score.",
        output_type=SampleOutput,
    )


def _use_up_timeouts(client, count):
    """Make count calls that are planned to time out, ignoring their errors."""
    for _ in range(count):
        with pytest.raises(RetryableError):
            _complete(client)


# ---------- planned timeouts ----------


def test_fault_injector_first_planned_call_raises_retryable_error():
    plan = FaultPlan(agent=AgentName.RISK_SCORING, timeouts=1)
    client = FaultInjectingLLMClient(_inner_client(), plan)

    with pytest.raises(RetryableError):
        _complete(client)


def test_fault_injector_planned_failure_is_a_timeout():
    plan = FaultPlan(agent=AgentName.RISK_SCORING, timeouts=1)
    client = FaultInjectingLLMClient(_inner_client(), plan)

    with pytest.raises(RetryableError) as caught:
        _complete(client)

    assert caught.value.error_type == "timeout"


def test_fault_injector_timeout_has_unknown_tokens():
    # A real timeout has no usage to read, so a simulated one has none either.
    plan = FaultPlan(agent=AgentName.RISK_SCORING, timeouts=1)
    client = FaultInjectingLLMClient(_inner_client(), plan)

    with pytest.raises(RetryableError) as caught:
        _complete(client)

    assert [caught.value.input_tokens, caught.value.output_tokens] == [None, None]


def test_fault_injector_timed_out_call_never_reaches_inner_client():
    plan = FaultPlan(agent=AgentName.RISK_SCORING, timeouts=1)
    client = FaultInjectingLLMClient(_ExplodingClient(), plan)

    with pytest.raises(RetryableError):
        _complete(client)  # _ExplodingClient raises AssertionError if reached


def test_fault_injector_second_of_two_planned_calls_also_times_out():
    plan = FaultPlan(agent=AgentName.RISK_SCORING, timeouts=2)
    client = FaultInjectingLLMClient(_inner_client(), plan)
    _use_up_timeouts(client, 1)

    with pytest.raises(RetryableError):
        _complete(client)


def test_fault_injector_call_after_planned_timeouts_reaches_inner_client():
    # SCN-07: two timeouts, then attempt 3 succeeds.
    plan = FaultPlan(agent=AgentName.RISK_SCORING, timeouts=2)
    client = FaultInjectingLLMClient(_inner_client(), plan)
    _use_up_timeouts(client, 2)

    result = _complete(client)

    assert result.output == SampleOutput(**ANSWER)


def test_fault_injector_three_timeouts_fail_the_third_attempt():
    # SCN-08: with max_attempts = 3, three timeouts make every attempt fail.
    plan = FaultPlan(agent=AgentName.RISK_SCORING, timeouts=3)
    client = FaultInjectingLLMClient(_inner_client(), plan)
    _use_up_timeouts(client, 2)

    with pytest.raises(RetryableError):
        _complete(client)


def test_fault_injector_zero_timeouts_passes_the_call_through():
    plan = FaultPlan(agent=AgentName.RISK_SCORING, timeouts=0)
    client = FaultInjectingLLMClient(_inner_client(), plan)

    result = _complete(client)

    assert result.output == SampleOutput(**ANSWER)


# ---------- other agents ----------


def test_fault_injector_other_agent_is_never_faulted():
    plan = FaultPlan(agent=AgentName.RISK_SCORING, timeouts=3)
    client = FaultInjectingLLMClient(_inner_client(), plan)

    result = _complete(client, agent=AgentName.INTAKE)

    assert result.output == SampleOutput(**ANSWER)


def test_fault_injector_other_agent_calls_do_not_use_up_planned_timeouts():
    plan = FaultPlan(agent=AgentName.RISK_SCORING, timeouts=1)
    client = FaultInjectingLLMClient(_inner_client(), plan)
    _complete(client, agent=AgentName.INTAKE)

    with pytest.raises(RetryableError):
        _complete(client)


# ---------- parse_fault_flag ----------


def test_parse_fault_flag_agent_and_count_give_a_plan():
    plan = parse_fault_flag("risk_scoring:2")

    assert plan == FaultPlan(agent=AgentName.RISK_SCORING, timeouts=2)


def test_parse_fault_flag_none_gives_no_plan():
    plan = parse_fault_flag("none")

    assert plan is None


def test_parse_fault_flag_unknown_agent_raises_value_error():
    with pytest.raises(ValueError):
        parse_fault_flag("pricing:2")


def test_parse_fault_flag_count_that_is_not_a_number_raises_value_error():
    with pytest.raises(ValueError):
        parse_fault_flag("risk_scoring:two")


def test_parse_fault_flag_negative_count_raises_value_error():
    with pytest.raises(ValueError):
        parse_fault_flag("risk_scoring:-1")


def test_parse_fault_flag_without_a_colon_raises_value_error():
    with pytest.raises(ValueError):
        parse_fault_flag("risk_scoring")


def test_parse_fault_flag_non_ascii_digit_gets_the_usage_message():
    with pytest.raises(ValueError, match="AGENT:TIMEOUTS"):
        parse_fault_flag("risk_scoring:\u00b2")
