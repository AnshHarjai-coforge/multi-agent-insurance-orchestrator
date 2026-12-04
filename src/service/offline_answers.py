"""Turn live cases into the offline answers that `--llm fake` replays (Phase 7).

Each live attempt event keeps the model's answer, still labelled by the privacy
layer (ADR-0006). A scenario's offline file is rebuilt from its newest live case,
but only when that case reached the scenario's expected result with nothing
rejected, so one off run cannot break the end-to-end tests.
"""

from pathlib import Path

from pydantic import JsonValue

from src.schemas.case import CaseRecord
from src.schemas.common import AgentName
from src.schemas.scenario import ScenarioExpectation
from src.schemas.trace import CaseEvent
from src.storage.case_store import CaseStore


def answers_from_events(events: list[CaseEvent]) -> dict[AgentName, JsonValue]:
    """Return the model's answer for each agent that called it, keyed by agent."""
    raise NotImplementedError


def answer_problems(
    case: CaseRecord, events: list[CaseEvent], expected: ScenarioExpectation
) -> list[str]:
    """List why a case's answers should not replace a scenario's offline file."""
    raise NotImplementedError


def save_offline_answers(
    store: CaseStore, synthetic_data_dir: Path, latest: int
) -> list[str]:
    """Rewrite the offline files from the latest live cases; return one line each."""
    raise NotImplementedError
