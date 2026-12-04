"""When an agent fails: retry it, then send the case to a human (PRD K, N)."""

from langgraph.errors import NodeError
from langgraph.runtime import Runtime
from langgraph.types import Command, RetryPolicy

from src.config import Settings
from src.orchestration.context import RunContext
from src.orchestration.state import CaseState
from src.schemas.recommendation import ReasonCode


def retry_policy(settings: Settings) -> RetryPolicy:
    """Return the one retry policy every agent node uses."""
    raise NotImplementedError


def escalation_reason(error: BaseException) -> ReasonCode:
    """Return the reason code for an agent that failed with this error."""
    raise NotImplementedError


def escalate_on_agent_failure(
    state: CaseState, error: NodeError, runtime: Runtime[RunContext]
) -> Command[str]:
    """Write the escalation for a failed agent and send the case to escalate."""
    raise NotImplementedError
