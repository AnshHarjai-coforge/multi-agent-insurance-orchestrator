"""The shape of one event in a case's timeline, the local trace (PRD J.2, M.2)."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, JsonValue

from src.schemas.common import AgentName


class EventType(StrEnum):
    """The seven kinds of event in a case's timeline (PRD J.2)."""

    CASE_SUBMITTED = "case.submitted"
    ATTEMPT_STARTED = "agent.attempt_started"
    ATTEMPT_SUCCEEDED = "agent.attempt_succeeded"
    ATTEMPT_FAILED = "agent.attempt_failed"
    # An agent that never ran because the case escalated before it.
    AGENT_SKIPPED = "agent.skipped"
    CASE_ESCALATED = "case.escalated"
    CASE_DECIDED = "case.decided"


class CaseEvent(BaseModel):
    """One row of the append-only case_events table.

    case_id and seq together name the event, so it needs no ID of its own.
    """

    case_id: str
    # 1, 2, 3 ... in the order the events happened within the case.
    seq: int
    type: EventType
    # None for case events; set for agent events.
    agent: AgentName | None
    # Set only for attempt events; a skipped agent made no attempt.
    attempt: int | None
    ts: datetime
    # What the event carries, for example what an agent received or produced, and
    # the LLM call's deployment, tokens and cost.
    payload: dict[str, JsonValue]


class TraceRow(BaseModel):
    """One agent attempt as the trace table shows it: a start and its finish joined.

    A skipped agent gets a row too, with no attempt, so the table names all four.
    """

    agent: AgentName
    # None for a skipped agent, which made no attempt.
    attempt: int | None
    # "succeeded", "failed", "unfinished" when the run stopped mid-attempt, or
    # "skipped" when the case escalated before the agent.
    status: str
    # For a skipped agent, when the skip was recorded.
    started_at: datetime
    # None while unfinished.
    duration_ms: int | None
    # The model the attempt called, or was set to call when it failed before
    # any call; None when it succeeded without an LLM call.
    deployment: str | None
    # None when the attempt made no LLM call, or its tokens are unknown.
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    # How long the model call took, inside the attempt; None with no LLM call.
    llm_duration_ms: int | None
    # Set only on a failed attempt.
    error_type: str | None
    # Set only on a failed attempt: whether LangGraph may try it again. The app
    # needs it to tell "retrying" from "failed" while a case runs.
    retryable: bool | None
