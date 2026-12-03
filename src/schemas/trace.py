"""The shape of one event in a case's timeline, the local trace (PRD J.2, M.2)."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, JsonValue

from src.schemas.common import AgentName


class EventType(StrEnum):
    """The kinds of event Phase 5 records. Phase 6 and 8 add the other three."""

    CASE_SUBMITTED = "case.submitted"
    ATTEMPT_STARTED = "agent.attempt_started"
    ATTEMPT_SUCCEEDED = "agent.attempt_succeeded"
    ATTEMPT_FAILED = "agent.attempt_failed"


class CaseEvent(BaseModel):
    """One row of the append-only case_events table.

    case_id and seq together name the event, so it needs no ID of its own.
    """

    case_id: str
    # 1, 2, 3 ... in the order the events happened within the case.
    seq: int
    type: EventType
    # None for case events; set for agent attempt events.
    agent: AgentName | None
    attempt: int | None
    ts: datetime
    # What the event carries, for example what an agent received or produced, and
    # the LLM call's deployment, tokens and cost.
    payload: dict[str, JsonValue]
