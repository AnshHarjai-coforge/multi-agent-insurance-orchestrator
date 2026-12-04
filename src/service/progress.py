"""Each agent's progress and key result, for the app's pipeline strip (PRD L, FR-3).

Everything comes from the trace rows and the agents' result slots, so the strip
agrees with the trace table and the case's final state.
"""

from pydantic import JsonValue

from src.schemas.common import AgentName
from src.schemas.progress import AgentProgress
from src.schemas.trace import TraceRow


def agent_progress(rows: list[TraceRow], finished: bool) -> list[AgentProgress]:
    """Return the progress of the four agents, in pipeline order."""
    raise NotImplementedError


def key_result(agent: AgentName, slot: dict[str, JsonValue]) -> str:
    """Return the one line that sums up what an agent produced."""
    raise NotImplementedError


def escalation_line(escalation: dict[str, JsonValue]) -> str:
    """Return one line saying why a case escalated."""
    raise NotImplementedError
