import json

import pytest

from src.llm.errors import RetryableError
from src.llm.fake import FakeLLMClient, load_offline_answers, write_offline_answers
from src.schemas.common import AgentName
from tests.helpers import SampleOutput

INTAKE_ANSWER = {"summary": "Commuter, no incidents mentioned.", "flagged": False}
RISK_ANSWER = {"summary": "Score driven by one accident.", "flagged": True}


def _complete(client, agent=AgentName.INTAKE):
    """Call the client the way an agent would, with fixed prompt values."""
    return client.complete(
        agent=agent,
        deployment="claude-sonnet-5",
        effort="low",
        system="You are the intake agent.",
        user="<applicant_statement>Drive to work.</applicant_statement>",
        output_type=SampleOutput,
    )


# ---------- scripted answers ----------


def test_fake_complete_returns_scripted_answer_as_requested_model():
    client = FakeLLMClient({AgentName.INTAKE: INTAKE_ANSWER})

    result = _complete(client)

    assert result.output == SampleOutput(**INTAKE_ANSWER)


def test_fake_complete_picks_the_calling_agents_answer():
    client = FakeLLMClient(
        {AgentName.INTAKE: INTAKE_ANSWER, AgentName.RISK_SCORING: RISK_ANSWER}
    )

    result = _complete(client, agent=AgentName.RISK_SCORING)

    assert result.output.summary == "Score driven by one accident."


def test_fake_complete_same_call_twice_gives_same_answer():
    client = FakeLLMClient({AgentName.INTAKE: INTAKE_ANSWER})
    first = _complete(client)

    second = _complete(client)

    assert second.output == first.output


# ---------- call details ----------


def test_fake_complete_reports_the_deployment_it_was_given():
    client = FakeLLMClient({AgentName.INTAKE: INTAKE_ANSWER})

    result = _complete(client)

    assert result.deployment == "claude-sonnet-5"


def test_fake_complete_costs_zero_tokens():
    client = FakeLLMClient({AgentName.INTAKE: INTAKE_ANSWER})

    result = _complete(client)

    assert [result.input_tokens, result.output_tokens] == [0, 0]


def test_fake_complete_takes_zero_time():
    client = FakeLLMClient({AgentName.INTAKE: INTAKE_ANSWER})

    result = _complete(client)

    assert result.duration_ms == 0


def test_fake_complete_stops_at_end_of_turn():
    client = FakeLLMClient({AgentName.INTAKE: INTAKE_ANSWER})

    result = _complete(client)

    assert result.stop_reason == "end_turn"


def test_fake_complete_has_no_request_id():
    client = FakeLLMClient({AgentName.INTAKE: INTAKE_ANSWER})

    result = _complete(client)

    assert result.request_id is None


# ---------- failures ----------


def test_fake_complete_answer_breaking_schema_raises_output_invalid():
    # The real client raises the same error for output that does not fit the
    # schema, so the fake can exercise the "bad output is retried" path.
    client = FakeLLMClient({AgentName.INTAKE: {"summary": "missing the flag"}})

    with pytest.raises(RetryableError) as caught:
        _complete(client)

    assert caught.value.error_type == "output_invalid"


def test_fake_complete_unscripted_agent_raises_key_error():
    # A missing scripted answer is a mistake in the test setup, so it fails loudly
    # instead of looking like an LLM failure that would be retried.
    client = FakeLLMClient({AgentName.INTAKE: INTAKE_ANSWER})

    with pytest.raises(KeyError):
        _complete(client, agent=AgentName.RECOMMENDATION)


# ---------- offline answers ----------


def _write_offline_file(synthetic_dir, scenario_id, text):
    """Write one offline answers file where load_offline_answers looks for it."""
    folder = synthetic_dir / "offline_llm_responses"
    folder.mkdir()
    (folder / f"{scenario_id}.json").write_text(text)


def test_load_offline_answers_keys_each_answer_by_agent(tmp_path):
    _write_offline_file(tmp_path, "SCN-01", json.dumps({"intake": INTAKE_ANSWER}))

    answers = load_offline_answers(tmp_path, "SCN-01")

    assert answers == {AgentName.INTAKE: INTAKE_ANSWER}


def test_load_offline_answers_unknown_agent_raises_value_error(tmp_path):
    _write_offline_file(tmp_path, "SCN-01", json.dumps({"pricing": INTAKE_ANSWER}))

    with pytest.raises(ValueError):
        load_offline_answers(tmp_path, "SCN-01")


def test_load_offline_answers_missing_scenario_raises_file_not_found(tmp_path):
    _write_offline_file(tmp_path, "SCN-01", "{}")

    with pytest.raises(FileNotFoundError):
        load_offline_answers(tmp_path, "SCN-99")


# ---------- write_offline_answers ----------


def test_write_offline_answers_can_be_read_back(tmp_path):
    (tmp_path / "offline_llm_responses").mkdir()
    answers = {AgentName.INTAKE: INTAKE_ANSWER, AgentName.RISK_SCORING: RISK_ANSWER}

    write_offline_answers(tmp_path, "SCN-01", answers)

    assert load_offline_answers(tmp_path, "SCN-01") == answers
