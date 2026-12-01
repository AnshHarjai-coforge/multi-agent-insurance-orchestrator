"""What the Intake agent produces (F.1)."""

from enum import StrEnum

from pydantic import BaseModel, JsonValue

from src.schemas.application import NormalizedApplication
from src.schemas.common import Issue, RejectedLlmItem
from src.schemas.evidence import EvidenceRef, EvidenceStatus


class Processability(StrEnum):
    """How much of the application can be worked on."""

    # Everything needed is present and valid.
    FULL = "FULL"
    # Some critical fields are missing or invalid; the case continues and is referred.
    PARTIAL = "PARTIAL"
    # Nothing usable; the case goes straight to a human.
    NONE = "NONE"


class FactOrigin(StrEnum):
    """Who produced a fact."""

    # Read by Python from a structured field.
    DETERMINISTIC = "DETERMINISTIC"
    # Read by the LLM from the applicant's free-text statement.
    INTERPRETED = "INTERPRETED"


class LlmStatus(StrEnum):
    """Whether the agent's LLM call ran."""

    COMPLETED = "COMPLETED"
    # Skipped on purpose, for example when the application is unusable.
    SKIPPED = "SKIPPED"


class ExtractedFact(BaseModel):
    """One fact about the applicant, with the evidence behind it."""

    # A stable ID such as "F-001", so later agents can cite it.
    fact_id: str
    # For example "driver_age" or "commercial_use_indicated".
    name: str
    value: JsonValue
    origin: FactOrigin
    # The LLM's own confidence from 0 to 1; None for deterministic facts.
    confidence: float | None
    evidence: list[EvidenceRef]
    evidence_status: EvidenceStatus


class IntakeResult(BaseModel):
    """Everything Intake hands on: the cleaned application, facts and problems."""

    # None when nothing in the application was usable.
    application: NormalizedApplication | None
    processability: Processability
    facts: list[ExtractedFact]
    issues: list[Issue]
    clarification_questions: list[str]
    rejected_llm_items: list[RejectedLlmItem]
    llm_status: LlmStatus
    # Why the LLM call was skipped; None when it ran.
    llm_skip_reason: str | None
    summary: str
