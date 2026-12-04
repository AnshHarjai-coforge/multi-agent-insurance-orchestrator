"""When an agent fails: retry it, then send the case to a human (PRD K, N).

LangGraph's RetryPolicy is the one retry mechanism. When it gives up, or the
error is not worth retrying, LangGraph calls the node's error handler, which
writes the escalation and sends the case to escalate. No exception leaves the
graph, and the earlier agents' results stay in the state.
"""

import logging

from langgraph.errors import NodeError
from langgraph.runtime import Runtime
from langgraph.types import Command, RetryPolicy
from pydantic import JsonValue

from src.config import Settings
from src.llm.errors import LLMRefusalError, error_type_of, is_retryable
from src.orchestration.context import RunContext
from src.orchestration.nodes import ESCALATE
from src.orchestration.state import CaseState
from src.schemas.case import Escalation
from src.schemas.common import AgentName
from src.schemas.recommendation import ReasonCode

logger = logging.getLogger(__name__)


def retry_policy(settings: Settings) -> RetryPolicy:
    """Return the one retry policy every agent node uses, built from Settings.

    retry_on=is_retryable is needed: LangGraph's default would retry a bug in our
    code but not a plain timeout (PRD Q, Phase 5), and only our RetryableError
    is worth another try.
    """
    # RetryPolicy is LangGraph's own description of how to retry a node: how
    # many attempts, how long to wait between them, and which errors qualify.
    return RetryPolicy(
        max_attempts=settings.max_attempts,
        initial_interval=settings.retry_initial_seconds,
        backoff_factor=settings.retry_backoff_factor,
        max_interval=settings.retry_max_seconds,
        jitter=settings.retry_jitter,
        retry_on=is_retryable,
    )


def escalation_reason(error: BaseException) -> ReasonCode:
    """Return the reason code for an agent that failed with this error.

    A refusal gets its own code, because a human should see that the model
    declined (ADR-0003). Every other failure is a PIPELINE_FAILURE.
    """
    if isinstance(error, LLMRefusalError):
        return ReasonCode.MODEL_REFUSAL
    return ReasonCode.PIPELINE_FAILURE


def escalate_on_agent_failure(
    state: CaseState, error: NodeError, runtime: Runtime[RunContext]
) -> Command[str]:
    """Write the escalation for a failed agent and send the case to escalate.

    LangGraph calls this after the node's last attempt failed: after all
    max_attempts for a retryable error, after the first for any other. The
    failed attempt is already in the trace (run_attempt recorded it).

    Args:
        state: the case state; unused, but LangGraph passes it first.
        error: LangGraph's note of which node failed and with what exception.
            LangGraph finds this parameter by its type, NodeError.
        runtime: holds the recorder, which knows the failed agent's last
            attempt number, since NodeError does not carry it.
    """
    agent = AgentName(error.node)
    error_type = error_type_of(error.error)
    recorder = runtime.context.recorder
    log_failure(recorder.case_id, agent, error_type, error.error)
    escalation = Escalation(
        reason_code=escalation_reason(error.error),
        failed_agent=agent,
        error_type=error_type,
        attempts=recorder.last_attempt(agent),
    )
    slot: dict[str, JsonValue] = escalation.model_dump(mode="json")
    # Command lets one return value both update the state and name the next
    # node, which is how an error handler leaves the failed node's normal path.
    return Command(update={"escalation": slot}, goto=ESCALATE)


def log_failure(
    case_id: str, agent: AgentName, error_type: str, error: BaseException
) -> None:
    """Log an ERROR for a failure that a person must fix (PRD N).

    A bad setting, a contract error and a bug in our code fail the same way on
    every case, so the case alone is not enough: the log says so, with a fix
    hint for settings and the traceback for a bug, which is the only place it
    is kept. Timeouts, rate limits and refusals are left to the trace.
    """
    if error_type == "configuration":
        logger.error(
            "case %s: %s cannot reach the model; check ANTHROPIC_FOUNDRY_RESOURCE, "
            "ANTHROPIC_FOUNDRY_API_KEY and the deployment names",
            case_id,
            agent,
        )
    elif error_type == "contract":
        logger.error("case %s: %s broke a data contract (a bug)", case_id, agent)
    elif error_type == "unexpected":
        logger.error(
            "case %s: %s failed with a bug in our code", case_id, agent, exc_info=error
        )
