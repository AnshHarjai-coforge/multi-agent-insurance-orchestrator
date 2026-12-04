"""The shape of one submitted case, its escalation and its decision (PRD G, J.1, K)."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, JsonValue

from src.schemas.common import AgentName
from src.schemas.recommendation import Outcome, ReasonCode


class CaseStatus(StrEnum):
    """Where a case is: still running (or crashed), or finished with a decision."""

    RUNNING = "RUNNING"
    DECIDED = "DECIDED"


class Escalation(BaseModel):
    """Why a case went to a human without a normal recommendation.

    Two things escalate a case: an unusable application (Intake NONE), and an
    agent that failed for good (the error handler, PRD N). Which agents ran is
    shown by which slots are filled, so it is not stored here.
    """

    # INVALID_APPLICATION, PIPELINE_FAILURE or MODEL_REFUSAL.
    reason_code: ReasonCode
    # The next three are set only when an agent failed; None for an unusable
    # application, where no agent failed.
    failed_agent: AgentName | None
    # The error_type of the failed attempt, for example "timeout" or "refusal".
    error_type: str | None
    # How many attempts the failed agent made, the last one included.
    attempts: int | None


class SystemDecision(BaseModel):
    """The case's final answer: from the recommendation, or REFER on escalation.

    Which model answered each step is on that step's attempt events, and the
    prompts are pinned by the code's git commit, so neither is repeated here.
    """

    outcome: Outcome
    reason_codes: list[ReasonCode]
    # The escalated case has no risk result, so this is the one place it is kept.
    policy_version: str


class CaseRecord(BaseModel):
    """One row of the cases table: who submitted what, and how the case ended."""

    # One submission; it runs once, so it is also the run ID.
    case_id: str
    # From the payload. The same application can be submitted more than once.
    application_id: str
    # None when the application came from a JSON file rather than a scenario.
    scenario_id: str | None
    # "foundry" or "fake". Fake runs cost nothing and are left out of spend totals.
    llm_mode: str
    submitted_at: datetime
    # The graph's last state; None until the run finishes.
    final_state: dict[str, JsonValue] | None
    # The LangSmith root run, for a deep link; None when LangSmith is off.
    langsmith_run_id: str | None
    # RUNNING from creation until the decision is saved. A case that stays
    # RUNNING with no run going has crashed and is re-submitted.
    status: CaseStatus
    # Set together with status DECIDED; None while running.
    outcome: Outcome | None
    decided_at: datetime | None
