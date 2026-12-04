"""The shape of one agent's progress in a case, for the app's pipeline strip (PRD L)."""

from pydantic import BaseModel

from src.schemas.common import AgentName


class AgentProgress(BaseModel):
    """Where one agent is in a case, and what its attempts measured so far.

    Built from the agent's trace rows, so it agrees with the trace table.
    """

    agent: AgentName
    # "pending", "running", "retrying", "succeeded", "failed" or "skipped" (FR-3).
    status: str
    # Attempts started so far; 0 while pending or when skipped.
    attempts: int
    # The finished attempts' times added up.
    duration_ms: int
    # The model the latest attempt called; None before any attempt.
    deployment: str | None
    # The known tokens and cost added up; a timed-out call's are unknown (R7).
    input_tokens: int
    output_tokens: int
    cost_usd: float
