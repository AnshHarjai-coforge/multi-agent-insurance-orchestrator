"""The LLMClient interface, the result of a call, and the Foundry client (PRD P.3, N).

Agents only see the LLMClient interface. This file is the one place in the project
that imports the anthropic SDK.
"""

import time
from typing import Any, Protocol

import anthropic
import langsmith
from anthropic.types import Message
from pydantic import BaseModel, ValidationError

from src.config import Effort, Settings
from src.llm.cost import call_cost_parts_usd
from src.llm.errors import LLMRefusalError, NonRetryableError, RetryableError
from src.schemas.common import AgentName


# The [OutputT: BaseModel] part says: the output is whichever Pydantic model the
# caller asked for. Without it, mypy would only know "some model", and every
# agent would have to check the type it got back.
class LLMResult[OutputT: BaseModel](BaseModel):
    """A successful LLM call: the parsed answer and the details the trace records.

    Cost is not stored: the cost module works it out from the deployment and the
    tokens in Phase 7.
    """

    output: OutputT
    # The deployment that answered. It also decides the price.
    deployment: str
    input_tokens: int
    # Includes adaptive-thinking tokens, which are billed as output.
    output_tokens: int
    duration_ms: int
    stop_reason: str | None
    # The Foundry request ID, for support tickets; None for the fake client.
    request_id: str | None


# A Protocol describes the methods a client must have without inheritance: any
# class with a matching complete() method counts as an LLMClient. It is the
# project's only interface, because it has real implementations today (Foundry,
# fake, fault injector).
class LLMClient(Protocol):
    """Anything that can make one structured LLM call for an agent."""

    def complete[OutputT: BaseModel](
        self,
        agent: AgentName,
        deployment: str,
        effort: Effort,
        system: str,
        user: str,
        output_type: type[OutputT],
    ) -> LLMResult[OutputT]:
        """Ask the model and return its answer as an output_type instance.

        Raises:
            RetryableError: the call may succeed if tried again.
            NonRetryableError: the call would fail the same way again.
        """
        ...


def traced_outputs(result: LLMResult[Any], settings: Settings) -> dict[str, Any]:
    """Describe a finished call for LangSmith: the answer, stop reason, tokens and cost.

    usage_metadata is the key LangSmith reads token counts and costs from. The
    cost is ours (R6): LangSmith has no price for our deployment names. The answer
    is still labelled here: the privacy layer swaps the labels back after this call.
    """
    costs = call_cost_parts_usd(
        settings, result.deployment, result.input_tokens, result.output_tokens
    )
    return {
        "output": result.output.model_dump(mode="json"),
        "stop_reason": result.stop_reason,
        "usage_metadata": {
            "input_tokens": result.input_tokens,
            "output_tokens": result.output_tokens,
            "total_tokens": result.input_tokens + result.output_tokens,
            "input_cost": costs[0],
            "output_cost": costs[1],
            "total_cost": costs[0] + costs[1],
        },
    }


class FoundryLLMClient:
    """Calls Claude on Microsoft Foundry and turns every SDK failure into our errors."""

    def __init__(
        self,
        sdk_client: anthropic.AnthropicFoundry,
        max_tokens: int,
        settings: Settings,
    ) -> None:
        """Keep the SDK client, the output limit, and the settings with the prices.

        The prices let each traced call carry its cost to LangSmith (R6).
        """
        self.sdk_client = sdk_client
        self.max_tokens = max_tokens
        self.settings = settings

    def complete[OutputT: BaseModel](
        self,
        agent: AgentName,
        deployment: str,
        effort: Effort,
        system: str,
        user: str,
        output_type: type[OutputT],
    ) -> LLMResult[OutputT]:
        """Make one call, recorded as an "llm" run in LangSmith when tracing is on.

        The run is nested under the graph step that made it. Its inputs are the
        labelled prompts (ADR-0006); a failure is recorded on the run and raised.

        Raises:
            RetryableError: timeout, rate limit, outage, or unusable output.
            NonRetryableError: bad configuration or request; LLMRefusalError
                when the model declines.
        """
        # trace() does nothing when tracing is off. ls_provider and ls_model_name
        # are the metadata keys LangSmith reads to label the model.
        with langsmith.trace(
            name="claude",
            run_type="llm",
            inputs={
                "agent": agent,
                "deployment": deployment,
                "effort": effort,
                "system": system,
                "user": user,
            },
            metadata={"ls_provider": "anthropic", "ls_model_name": deployment},
        ) as run:
            result = self.call_model(deployment, effort, system, user, output_type)
            run.end(outputs=traced_outputs(result, self.settings))
        return result

    def call_model[OutputT: BaseModel](
        self,
        deployment: str,
        effort: Effort,
        system: str,
        user: str,
        output_type: type[OutputT],
    ) -> LLMResult[OutputT]:
        """Make one structured call and return the answer as an output_type instance.

        `messages.create` with a JSON format is used instead of `messages.parse`,
        because parse checks the JSON before we can see stop_reason: a refusal
        would look like bad output and be retried, and its tokens would be lost
        (Phase 3 decision, R2). Thinking is not sent: adaptive thinking is
        already the default on both models.

        Raises:
            RetryableError: timeout, rate limit, outage, or unusable output.
            NonRetryableError: bad configuration or request; LLMRefusalError
                when the model declines.
        """
        started = time.perf_counter()
        try:
            message = self.sdk_client.messages.create(
                model=deployment,
                max_tokens=self.max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_config={
                    "effort": effort,
                    # transform_schema is the SDK's own function for turning a
                    # Pydantic model into a schema the API accepts.
                    "format": {
                        "type": "json_schema",
                        "schema": anthropic.transform_schema(output_type),
                    },
                },
            )
        except anthropic.APIError as error:
            raise map_sdk_error(error) from error
        duration_ms = round((time.perf_counter() - started) * 1000)
        return read_result(message, output_type, deployment, duration_ms)


def map_sdk_error(error: anthropic.APIError) -> RetryableError | NonRetryableError:
    """Translate an SDK exception into our error, most specific first (PRD N).

    The order matters: a timeout is a kind of connection error, so it is checked
    first.
    """
    message = error.message
    if isinstance(error, anthropic.APITimeoutError):
        return RetryableError("timeout", message)
    if isinstance(error, anthropic.APIConnectionError):
        return RetryableError("unavailable", message)
    if isinstance(error, anthropic.RateLimitError):
        return RetryableError("rate_limit", message)
    if isinstance(error, anthropic.APIStatusError):
        # Covers 500, 503 and 529 (overloaded) alike.
        if error.status_code >= 500:
            return RetryableError("unavailable", message)
        if isinstance(error, anthropic.AuthenticationError):
            return NonRetryableError("configuration", message)
        if isinstance(error, anthropic.PermissionDeniedError):
            return NonRetryableError("configuration", message)
        # A 404 here means the deployment name is wrong.
        if isinstance(error, anthropic.NotFoundError):
            return NonRetryableError("configuration", message)
        # 400 and every other 4xx: the same request would fail again.
        return NonRetryableError("request", message)
    return NonRetryableError("unexpected", message)


def read_result[OutputT: BaseModel](
    message: Message,
    output_type: type[OutputT],
    deployment: str,
    duration_ms: int,
) -> LLMResult[OutputT]:
    """Turn the SDK's reply into an LLMResult, or raise if it cannot be used.

    stop_reason is checked before the JSON is read, so a refusal is never mistaken
    for bad output. The failed calls were still billed, so their errors carry the
    token counts.

    Raises:
        LLMRefusalError: the model declined to answer.
        RetryableError: "output_invalid" when the answer was cut off, has no
            text, or does not fit output_type.
    """
    input_tokens = message.usage.input_tokens
    output_tokens = message.usage.output_tokens
    if message.stop_reason == "refusal":
        raise LLMRefusalError(
            f"{deployment} declined to answer", input_tokens, output_tokens
        )
    if message.stop_reason == "max_tokens":
        raise RetryableError(
            "output_invalid",
            "the answer was cut off at max_tokens",
            input_tokens,
            output_tokens,
        )
    text = answer_text(message)
    if text is None:
        raise RetryableError(
            "output_invalid", "the reply has no text", input_tokens, output_tokens
        )
    try:
        output = output_type.model_validate_json(text)
    except ValidationError as error:
        raise RetryableError(
            "output_invalid", str(error), input_tokens, output_tokens
        ) from error
    return LLMResult[OutputT](
        output=output,
        deployment=deployment,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        duration_ms=duration_ms,
        stop_reason=message.stop_reason,
        request_id=message._request_id,
    )


def answer_text(message: Message) -> str | None:
    """Return the text of the reply's first text block, or None if it has none.

    Thinking blocks come before the answer when adaptive thinking runs, so they
    are skipped.
    """
    for block in message.content:
        if block.type == "text":
            return block.text
    return None


def make_foundry_client(settings: Settings) -> FoundryLLMClient:
    """Build the real Foundry client from Settings; nothing is sent until a call.

    SDK retries are off (max_retries=0): LangGraph's RetryPolicy is the one retry
    mechanism, so 3 graph attempts never silently become 9 calls (PRD K).

    Raises:
        ValueError: a setting needed to reach Foundry is missing, or AUTH_MODE
            asks for Entra ID, which is not built yet (Phase 3 decision).
    """
    if settings.auth_mode != "api_key":
        raise ValueError(
            f"AUTH_MODE={settings.auth_mode} is not built yet; set AUTH_MODE=api_key"
        )
    if settings.anthropic_foundry_resource == "":
        raise ValueError("ANTHROPIC_FOUNDRY_RESOURCE is not set")
    if settings.anthropic_foundry_api_key is None:
        raise ValueError("ANTHROPIC_FOUNDRY_API_KEY is not set")
    sdk_client = anthropic.AnthropicFoundry(
        resource=settings.anthropic_foundry_resource,
        api_key=settings.anthropic_foundry_api_key.get_secret_value(),
        max_retries=0,
        timeout=settings.llm_timeout_seconds,
    )
    return FoundryLLMClient(sdk_client, settings.llm_max_tokens, settings)
