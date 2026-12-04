"""A fake LLM client with scripted answers, for tests, CI and offline runs."""

import json
from pathlib import Path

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


def load_offline_answers(
    synthetic_data_dir: Path, scenario_id: str
) -> dict[AgentName, JsonValue]:
    """Read one scenario's scripted answers for an offline run.

    The file is data/synthetic/offline_llm_responses/<scenario_id>.json and maps
    each agent name to its answer, for example {"intake": {...}}. Since Phase 7
    the answers are recorded from live runs (write_offline_answers).

    Raises:
        FileNotFoundError: the scenario has no offline answers file.
        ValueError: a key in the file is not an agent name.
    """
    path = synthetic_data_dir / "offline_llm_responses" / f"{scenario_id}.json"
    data = json.loads(path.read_text())
    answers: dict[AgentName, JsonValue] = {}
    for agent_name in data:
        answers[AgentName(agent_name)] = data[agent_name]
    return answers


def write_offline_answers(
    synthetic_data_dir: Path, scenario_id: str, answers: dict[AgentName, JsonValue]
) -> None:
    """Write one scenario's answers in the file load_offline_answers reads.

    The file is replaced if it exists. It is indented, so a change shows clearly
    in a git diff.
    """
    data: dict[str, JsonValue] = {}
    for agent in answers:
        data[str(agent)] = answers[agent]
    path = synthetic_data_dir / "offline_llm_responses" / f"{scenario_id}.json"
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
