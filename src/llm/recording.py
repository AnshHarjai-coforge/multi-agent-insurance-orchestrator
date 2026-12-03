"""Keep the details of each LLM call, so callers can show tokens and timings."""

from typing import Any

from pydantic import BaseModel

from src.config import Effort
from src.llm.client import LLMClient, LLMResult
from src.schemas.common import AgentName


class RecordingLLMClient:
    """Wraps any LLM client and keeps the result of every call that succeeded.

    Agents return only their own result, so the call details (deployment, tokens,
    duration) would otherwise be lost. A failed call is not kept here: its error
    already carries its token counts.
    """

    def __init__(self, inner: LLMClient) -> None:
        """Keep the client to pass calls on to, and start with no calls."""
        self.inner = inner
        # Any, because each agent asks for a different output model, and this list
        # holds the results of all of them.
        self.calls: list[LLMResult[Any]] = []

    def complete[OutputT: BaseModel](
        self,
        agent: AgentName,
        deployment: str,
        effort: Effort,
        system: str,
        user: str,
        output_type: type[OutputT],
    ) -> LLMResult[OutputT]:
        """Pass the call on, keep its result, and return it unchanged.

        Raises:
            RetryableError: passed on unchanged from the wrapped client.
            NonRetryableError: passed on unchanged from the wrapped client.
        """
        result = self.inner.complete(
            agent, deployment, effort, system, user, output_type
        )
        self.calls.append(result)
        return result
