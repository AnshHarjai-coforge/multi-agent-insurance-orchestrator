"""A fake LLM client with scripted answers, for tests, CI and offline runs."""

from pydantic import BaseModel, JsonValue, ValidationError

from src.config import Effort
from src.llm.client import LLMResult
from src.llm.errors import RetryableError
from src.schemas.common import AgentName


class FakeLLMClient:
    """Returns one scripted answer per agent, with no network and no cost."""

    def __init__(self, answers: dict[AgentName, JsonValue]) -> None:
        """Keep the scripted answer for each agent, as plain JSON data."""
        self.answers = answers

    def complete[OutputT: BaseModel](
        self,
        agent: AgentName,
        deployment: str,
        effort: Effort,
        system: str,
        user: str,
        output_type: type[OutputT],
    ) -> LLMResult[OutputT]:
        """Return the calling agent's scripted answer as an output_type instance.

        The prompt and effort are ignored; they are parameters only so this class
        has the same complete() method as the real client.

        Raises:
            KeyError: no answer is scripted for this agent (a test setup mistake).
            RetryableError: the scripted answer does not fit output_type, which
                is what the real client raises for output that broke the schema.
        """
        if agent not in self.answers:
            raise KeyError(f"no scripted answer for agent {agent}")
        try:
            output = output_type.model_validate(self.answers[agent])
        except ValidationError as error:
            raise RetryableError("output_invalid", str(error), 0, 0) from error
        return LLMResult[OutputT](
            output=output,
            deployment=deployment,
            input_tokens=0,
            output_tokens=0,
            duration_ms=0,
            stop_reason="end_turn",
            request_id=None,
        )
