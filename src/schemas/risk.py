"""What the Risk scoring agent produces (F.3)."""

from enum import StrEnum

from pydantic import BaseModel

from src.schemas.common import RejectedLlmItem
from src.schemas.evidence import EvidenceRef, EvidenceStatus


class RiskBand(StrEnum):
    """The score band, which limits the outcomes the system may choose."""

    APPROVE = "APPROVE"
    REFER = "REFER"
    DENY = "DENY"


class FactorDirection(StrEnum):
    """Whether a factor added or removed points."""

    INCREASES = "INCREASES"
    DECREASES = "DECREASES"


class RiskFactor(BaseModel):
    """One scoring rule that applied, with its points and the evidence behind it."""

    # A stable ID such as "RF-04", so the explanation can cite it.
    factor_id: str
    # The policy rule, for example "R-ACCIDENT-AT-FAULT".
    rule_id: str
    label: str
    points: int
    direction: FactorDirection
    input_fact_ids: list[str]
    # Copied from the input facts, so the score can be traced to source records.
    evidence: list[EvidenceRef]
    evidence_status: EvidenceStatus


class EligibilityHit(BaseModel):
    """A knockout or refer rule that matched. These work apart from the score."""

    # The policy rule, for example "K-DUI-60M" or "F-LICENSE-EXPIRED".
    rule_id: str
    label: str
    input_fact_ids: list[str]
    evidence: list[EvidenceRef]
    evidence_status: EvidenceStatus


class FactorCommentary(BaseModel):
    """The LLM's comment on one factor."""

    factor_id: str
    commentary: str


class Consideration(BaseModel):
    """A nuance the rules miss, spotted by the LLM. It never changes the score."""

    consideration_id: str
    summary: str
    evidence: list[EvidenceRef]
    evidence_status: EvidenceStatus
    warrants_human_review: bool


class RiskAssessment(BaseModel):
    """The score, how it was built, and the LLM's explanation of it."""

    score: int
    band: RiskBand
    base_points: int
    factors: list[RiskFactor]
    # Matched knockout rules: DENY is allowed whatever the score (gate G8).
    knockouts: list[EligibilityHit]
    # Matched refer rules: the case always goes to a human (gate G9).
    referrals: list[EligibilityHit]
    # Scoring inputs we could not get. They are listed, never treated as zero risk.
    missing_inputs: list[str]
    policy_version: str
    explanation: str
    factor_commentary: list[FactorCommentary]
    considerations: list[Consideration]
    # For example commentary on a factor ID that does not exist.
    rejected_llm_items: list[RejectedLlmItem]
