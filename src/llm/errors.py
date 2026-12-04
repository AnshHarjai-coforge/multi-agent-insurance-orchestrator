"""The errors an LLM call can raise, and which of them are worth retrying (PRD N).

Business problems (missing data, conflicts, unverified evidence) are data, never
exceptions. These classes are only for technical failures of the LLM call. Each
carries an error_type text that the trace records, so one class per kind of
failure is not needed.
"""


class RetryableError(Exception):
    """A failure that may go away on the next attempt.

    Examples: a timeout, a rate limit, an outage, or output that broke the schema.
    The token counts are set when the failed call was still billed (for example
    output that did not fit the schema), and stay None when they are unknown (for
    example a timeout), so the cost report never guesses.
    """

    def __init__(
        self,
        error_type: str,
        message: str,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
    ) -> None:
        """Keep the error type and token counts next to the message."""
        super().__init__(message)
        self.error_type = error_type
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens


class NonRetryableError(Exception):
    """A failure that would happen again on every attempt: bad credentials, bad request.

    The token counts follow the same rule as RetryableError.
    """

    def __init__(
        self,
        error_type: str,
        message: str,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
    ) -> None:
        """Keep the error type and token counts next to the message."""
        super().__init__(message)
        self.error_type = error_type
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens


class LLMRefusalError(NonRetryableError):
    """The model declined to answer. The case goes to a human (reason MODEL_REFUSAL).

    It is a class of its own because a refusal gets its own reason code, and it
    never triggers the model fallback (ADR-0005).
    """

    def __init__(
        self,
        message: str,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
    ) -> None:
        """Create the error with the fixed error type "refusal"."""
        super().__init__("refusal", message, input_tokens, output_tokens)


def is_retryable(error: BaseException) -> bool:
    """Tell whether a failed attempt should be tried again.

    Only a RetryableError counts. Anything else, including a bug in our own code,
    would fail the same way again. LangGraph's RetryPolicy calls this after each
    failed attempt (src/orchestration/failure.py).
    """
    return isinstance(error, RetryableError)


def error_type_of(error: BaseException) -> str:
    """Return the error_type the trace and the escalation record for a failure.

    Our LLM errors carry their own type ("timeout", "refusal" ...). Any other
    exception is a bug in our code, recorded as "unexpected".
    """
    if isinstance(error, RetryableError) or isinstance(error, NonRetryableError):
        return error.error_type
    return "unexpected"
