"""The Foundry client, with a fake SDK client so no test touches the network.

This is the one test file allowed to build anthropic SDK exceptions and messages
(Phase 3 decision): it is the only way to test how SDK failures are translated.
"""

import anthropic
import httpx2
import pytest
from anthropic.types import Message
from pydantic import SecretStr

from src.llm.client import (
    FoundryLLMClient,
    LLMResult,
    make_foundry_client,
    map_sdk_error,
    read_result,
    traced_outputs,
)
from src.llm.errors import LLMRefusalError, NonRetryableError, RetryableError
from src.schemas.common import AgentName
from tests.helpers import SampleOutput, make_settings

VALID_JSON = '{"summary": "Commuter, no incidents.", "flagged": false}'
TEST_API_KEY = SecretStr("test-key")
REQUEST = httpx2.Request("POST", "https://example.test/anthropic/v1/messages")


def _status_error(error_class, status):
    """Build an SDK HTTP error with the given status code."""
    response = httpx2.Response(status, request=REQUEST)
    return error_class(f"HTTP {status}", response=response, body=None)


def _message(content, stop_reason="end_turn", request_id="req_123"):
    """Build an SDK Message as Foundry would return it."""
    message = Message.model_validate(
        {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "claude-sonnet-5",
            "content": content,
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": 1200, "output_tokens": 340},
        }
    )
    # The SDK sets the request ID from the response header; a built message
    # has none until it is set here.
    message._request_id = request_id
    return message


def _text(text):
    """Return one text content block."""
    return {"type": "text", "text": text}


def _read(message):
    """Read a message the way the client does, asking for SampleOutput."""
    return read_result(message, SampleOutput, "claude-sonnet-5", 2500)


class _FakeMessages:
    """Stands in for sdk_client.messages: records the request, replies or fails."""

    def __init__(self, reply=None, error=None):
        self.reply = reply
        self.error = error
        self.sent = {}

    def create(self, **request):
        self.sent = request
        if self.error is not None:
            raise self.error
        return self.reply


class _FakeSDK:
    """Stands in for the AnthropicFoundry client."""

    def __init__(self, reply=None, error=None):
        self.messages = _FakeMessages(reply, error)


def _complete(sdk):
    """Call a FoundryLLMClient over a fake SDK the way an agent would."""
    client = FoundryLLMClient(sdk, max_tokens=16000, settings=make_settings())
    return client.complete(
        agent=AgentName.INTAKE,
        deployment="claude-sonnet-5",
        effort="low",
        system="You are the intake agent.",
        user="<applicant_statement>Drive to work.</applicant_statement>",
        output_type=SampleOutput,
    )


def _sent_request():
    """Make one successful call and return the request the SDK received."""
    sdk = _FakeSDK(reply=_message([_text(VALID_JSON)]))
    _complete(sdk)
    return sdk.messages.sent


# ---------- map_sdk_error ----------

# Each SDK failure, and the class and error_type it must become (PRD N).
SDK_ERRORS = [
    pytest.param(
        anthropic.APITimeoutError(request=REQUEST),
        RetryableError,
        "timeout",
        id="timeout",
    ),
    pytest.param(
        _status_error(anthropic.RateLimitError, 429),
        RetryableError,
        "rate_limit",
        id="rate_limit_429",
    ),
    pytest.param(
        _status_error(anthropic.InternalServerError, 500),
        RetryableError,
        "unavailable",
        id="server_error_500",
    ),
    pytest.param(
        _status_error(anthropic.InternalServerError, 529),
        RetryableError,
        "unavailable",
        id="overloaded_529",
    ),
    pytest.param(
        _status_error(anthropic.APIStatusError, 503),
        RetryableError,
        "unavailable",
        id="other_5xx_status",
    ),
    pytest.param(
        anthropic.APIConnectionError(request=REQUEST),
        RetryableError,
        "unavailable",
        id="connection_lost",
    ),
    pytest.param(
        _status_error(anthropic.AuthenticationError, 401),
        NonRetryableError,
        "configuration",
        id="bad_credentials_401",
    ),
    pytest.param(
        _status_error(anthropic.PermissionDeniedError, 403),
        NonRetryableError,
        "configuration",
        id="permission_denied_403",
    ),
    pytest.param(
        _status_error(anthropic.NotFoundError, 404),
        NonRetryableError,
        "configuration",
        id="unknown_deployment_404",
    ),
    pytest.param(
        _status_error(anthropic.BadRequestError, 400),
        NonRetryableError,
        "request",
        id="bad_request_400",
    ),
    pytest.param(
        _status_error(anthropic.APIStatusError, 413),
        NonRetryableError,
        "request",
        id="other_4xx_status_413",
    ),
    pytest.param(
        anthropic.APIResponseValidationError(
            response=httpx2.Response(200, request=REQUEST), body=None
        ),
        NonRetryableError,
        "unexpected",
        id="unreadable_response",
    ),
]


@pytest.mark.parametrize("sdk_error, expected_class, expected_type", SDK_ERRORS)
def test_map_sdk_error_gives_the_documented_class_and_error_type(
    sdk_error, expected_class, expected_type
):
    error = map_sdk_error(sdk_error)

    assert [type(error), error.error_type] == [expected_class, expected_type]


def test_map_sdk_error_keeps_the_sdk_message():
    error = map_sdk_error(_status_error(anthropic.RateLimitError, 429))

    assert str(error) == "HTTP 429"


# ---------- read_result: a good reply ----------


def test_read_result_parses_the_json_into_the_requested_model():
    result = _read(_message([_text(VALID_JSON)]))

    assert result.output == SampleOutput(
        summary="Commuter, no incidents.", flagged=False
    )


def test_read_result_skips_thinking_blocks_before_the_answer():
    # Adaptive thinking is on, so a reply can start with an (empty) thinking block.
    thinking = {"type": "thinking", "thinking": "", "signature": "sig"}

    result = _read(_message([thinking, _text(VALID_JSON)]))

    assert result.output.summary == "Commuter, no incidents."


def test_read_result_records_the_deployment_that_answered():
    result = _read(_message([_text(VALID_JSON)]))

    assert result.deployment == "claude-sonnet-5"


def test_read_result_records_input_tokens():
    result = _read(_message([_text(VALID_JSON)]))

    assert result.input_tokens == 1200


def test_read_result_records_output_tokens():
    result = _read(_message([_text(VALID_JSON)]))

    assert result.output_tokens == 340


def test_read_result_records_the_duration_it_was_given():
    result = _read(_message([_text(VALID_JSON)]))

    assert result.duration_ms == 2500


def test_read_result_records_the_stop_reason():
    result = _read(_message([_text(VALID_JSON)]))

    assert result.stop_reason == "end_turn"


def test_read_result_records_the_request_id():
    result = _read(_message([_text(VALID_JSON)]))

    assert result.request_id == "req_123"


# ---------- read_result: refusals ----------


def test_read_result_refusal_raises_refusal_error():
    with pytest.raises(LLMRefusalError):
        _read(_message([], stop_reason="refusal"))


def test_read_result_refusal_with_partial_text_is_still_a_refusal():
    # The reason the client checks stop_reason before reading the JSON: a refusal
    # must never look like bad output, which would be retried (ADR-0003).
    message = _message([_text('{"summary": "I can')], stop_reason="refusal")

    with pytest.raises(LLMRefusalError):
        _read(message)


def test_read_result_refusal_keeps_the_billed_tokens():
    with pytest.raises(LLMRefusalError) as caught:
        _read(_message([], stop_reason="refusal"))

    assert [caught.value.input_tokens, caught.value.output_tokens] == [1200, 340]


# ---------- read_result: output that cannot be used ----------

# Each reply the client cannot turn into the requested model.
BAD_REPLIES = [
    pytest.param(
        [_text('{"summary": "Comm')], "max_tokens", id="cut_off_at_max_tokens"
    ),
    pytest.param([], "end_turn", id="no_text_block"),
    pytest.param([_text("Sure! Here is the summary.")], "end_turn", id="not_json"),
    pytest.param(
        [_text('{"summary": "Commuter."}')], "end_turn", id="json_missing_a_field"
    ),
]


@pytest.mark.parametrize("content, stop_reason", BAD_REPLIES)
def test_read_result_unusable_reply_raises_output_invalid(content, stop_reason):
    with pytest.raises(RetryableError) as caught:
        _read(_message(content, stop_reason=stop_reason))

    assert caught.value.error_type == "output_invalid"


def test_read_result_output_invalid_keeps_the_billed_tokens():
    with pytest.raises(RetryableError) as caught:
        _read(_message([_text("not json")]))

    assert [caught.value.input_tokens, caught.value.output_tokens] == [1200, 340]


# ---------- FoundryLLMClient.complete: the request it sends ----------


def test_complete_sends_the_deployment_as_the_model():
    assert _sent_request()["model"] == "claude-sonnet-5"


def test_complete_sends_the_max_tokens_it_was_built_with():
    assert _sent_request()["max_tokens"] == 16000


def test_complete_sends_the_system_prompt():
    assert _sent_request()["system"] == "You are the intake agent."


def test_complete_sends_the_user_text_as_one_user_message():
    expected = [
        {
            "role": "user",
            "content": "<applicant_statement>Drive to work.</applicant_statement>",
        }
    ]

    assert _sent_request()["messages"] == expected


def test_complete_sends_the_effort():
    assert _sent_request()["output_config"]["effort"] == "low"


def test_complete_asks_for_json_matching_the_output_model():
    expected = {
        "type": "json_schema",
        "schema": anthropic.transform_schema(SampleOutput),
    }

    assert _sent_request()["output_config"]["format"] == expected


def test_complete_leaves_thinking_at_the_models_default():
    # Adaptive thinking is already the default on Sonnet 5 and Opus 5 (PRD F).
    assert "thinking" not in _sent_request()


# ---------- FoundryLLMClient.complete: the result ----------


def test_complete_returns_the_parsed_answer():
    sdk = _FakeSDK(reply=_message([_text(VALID_JSON)]))

    result = _complete(sdk)

    assert result.output == SampleOutput(
        summary="Commuter, no incidents.", flagged=False
    )


def test_complete_measures_its_duration_in_whole_milliseconds():
    sdk = _FakeSDK(reply=_message([_text(VALID_JSON)]))

    result = _complete(sdk)

    assert isinstance(result.duration_ms, int)


def test_complete_turns_an_sdk_timeout_into_a_retryable_timeout():
    sdk = _FakeSDK(error=anthropic.APITimeoutError(request=REQUEST))

    with pytest.raises(RetryableError) as caught:
        _complete(sdk)

    assert caught.value.error_type == "timeout"


def test_complete_turns_an_unknown_deployment_into_a_configuration_error():
    sdk = _FakeSDK(error=_status_error(anthropic.NotFoundError, 404))

    with pytest.raises(NonRetryableError) as caught:
        _complete(sdk)

    assert caught.value.error_type == "configuration"


def test_complete_refusal_raises_refusal_error():
    sdk = _FakeSDK(reply=_message([], stop_reason="refusal"))

    with pytest.raises(LLMRefusalError):
        _complete(sdk)


# ---------- make_foundry_client ----------


def _make(auth_mode="api_key", resource="my-resource", api_key=TEST_API_KEY):
    """Build the real client with test values; nothing is sent to the network."""
    settings = make_settings(
        auth_mode=auth_mode,
        anthropic_foundry_resource=resource,
        anthropic_foundry_api_key=api_key,
        llm_timeout_seconds=90.0,
        llm_max_tokens=16000,
    )
    return make_foundry_client(settings)


def test_make_foundry_client_turns_sdk_retries_off():
    # LangGraph is the one retry owner; SDK retries would hide extra calls (PRD K).
    assert _make().sdk_client.max_retries == 0


def test_make_foundry_client_sets_the_timeout():
    assert _make().sdk_client.timeout == 90.0


def test_make_foundry_client_keeps_max_tokens():
    assert _make().max_tokens == 16000


def test_make_foundry_client_missing_api_key_raises_value_error():
    with pytest.raises(ValueError):
        _make(api_key=None)


def test_make_foundry_client_empty_resource_raises_value_error():
    with pytest.raises(ValueError):
        _make(resource="")


def test_make_foundry_client_entra_id_is_not_built_yet():
    with pytest.raises(ValueError):
        _make(auth_mode="entra_id")


# ---------- traced_outputs ----------


def _sonnet_result():
    """A finished Sonnet call of 1,000 input and 1,000 output tokens."""
    return LLMResult[SampleOutput](
        output=SampleOutput(summary="ok", flagged=False),
        deployment="claude-sonnet-5",
        input_tokens=1_000,
        output_tokens=1_000,
        duration_ms=1200,
        stop_reason="end_turn",
        request_id="req_1",
    )


def test_traced_outputs_usage_holds_the_input_cost():
    outputs = traced_outputs(_sonnet_result(), make_settings())

    assert outputs["usage_metadata"]["input_cost"] == pytest.approx(0.002)


def test_traced_outputs_usage_holds_the_output_cost():
    outputs = traced_outputs(_sonnet_result(), make_settings())

    assert outputs["usage_metadata"]["output_cost"] == pytest.approx(0.01)


def test_traced_outputs_usage_holds_the_total_cost():
    outputs = traced_outputs(_sonnet_result(), make_settings())

    assert outputs["usage_metadata"]["total_cost"] == pytest.approx(0.012)
