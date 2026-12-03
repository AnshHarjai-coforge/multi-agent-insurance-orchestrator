import pytest

from src.llm.errors import RetryableError
from src.llm.fake import FakeLLMClient
from src.llm.faults import FaultInjectingLLMClient
from src.llm.recording import RecordingLLMClient
from src.schemas.common import AgentName
from src.schemas.scenario import FaultPlan
from tests.helpers import SampleOutput

ANSWER = {"summary": "Commuter, no incidents mentioned.", "flagged": False}


def _complete(client):
    """Call the client the way an agent would, with fixed prompt values."""
    return client.complete(
        agent=AgentName.INTAKE,
        deployment="claude-sonnet-5",
        effort="low",
        system="You are the intake agent.",
        user="<applicant_statement>Drive to work.</applicant_statement>",
        output_type=SampleOutput,
    )


def _timing_out_client():
    """Return a client whose first intake call times out."""
    plan = FaultPlan(agent=AgentName.INTAKE, timeouts=1)
    return FaultInjectingLLMClient(FakeLLMClient({AgentName.INTAKE: ANSWER}), plan)


def test_recorder_new_client_has_no_calls():
    client = RecordingLLMClient(FakeLLMClient({AgentName.INTAKE: ANSWER}))

    calls = client.calls

    assert calls == []


def test_recorder_passes_on_the_inner_answer():
    client = RecordingLLMClient(FakeLLMClient({AgentName.INTAKE: ANSWER}))

    result = _complete(client)

    assert result.output == SampleOutput(**ANSWER)


def test_recorder_keeps_one_call_per_successful_call():
    client = RecordingLLMClient(FakeLLMClient({AgentName.INTAKE: ANSWER}))
    _complete(client)

    _complete(client)

    assert len(client.calls) == 2


def test_recorder_keeps_the_deployment_that_answered():
    client = RecordingLLMClient(FakeLLMClient({AgentName.INTAKE: ANSWER}))

    _complete(client)

    assert client.calls[0].deployment == "claude-sonnet-5"


def test_recorder_passes_on_inner_errors():
    client = RecordingLLMClient(_timing_out_client())

    with pytest.raises(RetryableError):
        _complete(client)


def test_recorder_failed_call_is_not_kept():
    client = RecordingLLMClient(_timing_out_client())
    with pytest.raises(RetryableError):
        _complete(client)

    calls = client.calls

    assert calls == []
