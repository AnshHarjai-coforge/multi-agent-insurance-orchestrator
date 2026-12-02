"""What the Risk scoring agent produces (PRD F.3).

Only the parts Python produces are here. The parts the LLM adds (the explanation
of the score and the nuances the rules miss) come in Phase 4.
"""

from enum import StrEnum

from pydantic import BaseModel

from src.schemas.evidence import EvidenceRef


class RiskBand(StrEnum):
    """The score band, which limits the outcomes the system may choose."""

    APPROVE = "APPROVE"
    REFER = "REFER"
    DENY = "DENY"


class RiskFactor(BaseModel):
    """One scoring rule that applied, with its points and the evidence behind it."""

    # A stable ID such as "RF-04".
    factor_id: str
    # The policy rule, for example "R-ACCIDENT-AT-FAULT".
    rule_id: str
    label: str
    # Positive points add risk; negative points (for example a 5-star car) remove it.
    points: int
    input_fact_ids: list[str]
    # Copied from the input facts, so the score can be traced to source records.
    # Only verified facts are scored, so a factor needs no evidence status.
    evidence: list[EvidenceRef]


class EligibilityHit(BaseModel):
    """A knockout or refer rule that matched. These work apart from the score."""

    # The policy rule, for example "K-DUI-60M" or "F-LICENSE-EXPIRED".
    rule_id: str
    label: str
    input_fact_ids: list[str]
    # Copied from the input fact. Only verified facts are checked against these
    # rules, so a hit needs no evidence status.
    evidence: list[EvidenceRef]


class RiskAssessment(BaseModel):
    """The score and exactly how it was built."""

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
