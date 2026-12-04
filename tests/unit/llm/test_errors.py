from src.llm.errors import (
    LLMRefusalError,
    NonRetryableError,
    RetryableError,
    error_type_of,
    is_retryable,
)

# ---------- is_retryable ----------


def test_is_retryable_timeout_returns_true():
    assert is_retryable(RetryableError("timeout", "the call timed out")) is True


def test_is_retryable_configuration_error_returns_false():
    error = NonRetryableError("configuration", "unknown deployment")

    assert is_retryable(error) is False


def test_is_retryable_refusal_returns_false():
    assert is_retryable(LLMRefusalError("the model declined")) is False


def test_is_retryable_error_from_outside_the_gateway_returns_false():
    # A bug in our own code (for example a Pydantic ValidationError, which is a
    # ValueError) will fail the same way again, so it must never be retried.
    assert is_retryable(ValueError("bad value")) is False


# ---------- RetryableError ----------


def test_retryable_error_keeps_its_error_type():
    error = RetryableError("rate_limit", "too many requests")

    assert error.error_type == "rate_limit"


def test_retryable_error_message_is_its_text():
    error = RetryableError("rate_limit", "too many requests")

    assert str(error) == "too many requests"


def test_retryable_error_tokens_default_to_unknown():
    error = RetryableError("timeout", "the call timed out")

    assert [error.input_tokens, error.output_tokens] == [None, None]


def test_retryable_error_keeps_billed_tokens():
    error = RetryableError(
        "output_invalid", "bad JSON", input_tokens=900, output_tokens=40
    )

    assert [error.input_tokens, error.output_tokens] == [900, 40]


# ---------- NonRetryableError ----------


def test_non_retryable_error_keeps_its_error_type():
    error = NonRetryableError("request", "bad request")

    assert error.error_type == "request"


def test_non_retryable_error_tokens_default_to_unknown():
    error = NonRetryableError("request", "bad request")

    assert [error.input_tokens, error.output_tokens] == [None, None]


# ---------- LLMRefusalError ----------


def test_refusal_error_is_a_non_retryable_error():
    assert isinstance(LLMRefusalError("the model declined"), NonRetryableError)


def test_refusal_error_type_is_refusal():
    assert LLMRefusalError("the model declined").error_type == "refusal"


def test_refusal_error_keeps_billed_tokens():
    error = LLMRefusalError("the model declined", input_tokens=700, output_tokens=5)

    assert [error.input_tokens, error.output_tokens] == [700, 5]


# ---------- error_type_of ----------


def test_error_type_of_retryable_error_is_its_error_type():
    error_type = error_type_of(RetryableError("timeout", "the call timed out"))

    assert error_type == "timeout"


def test_error_type_of_refusal_is_refusal():
    error_type = error_type_of(LLMRefusalError("declined"))

    assert error_type == "refusal"


def test_error_type_of_non_retryable_error_is_its_error_type():
    error_type = error_type_of(NonRetryableError("configuration", "bad key"))

    assert error_type == "configuration"


def test_error_type_of_error_from_outside_the_gateway_is_unexpected():
    error_type = error_type_of(KeyError("intake"))

    assert error_type == "unexpected"
