"""The LLMClient interface, the result of a call, and the Foundry client (PRD P.3, N).

Agents only see the LLMClient interface. This file is the one place in the project
that imports the anthropic SDK.
"""

from typing import Protocol

from pydantic import BaseModel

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
        effort: str,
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
