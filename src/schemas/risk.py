"""What the Risk scoring agent produces (PRD F.3), and what its LLM is asked to return.

RiskNarrative and its parts are the LLM's proposal. It has no score field, so the
model is shown the score but has no way to give one. Python checks each item
before any of it reaches RiskAssessment, the accepted output.
"""

from enum import StrEnum

from pydantic import BaseModel

from src.schemas.evidence import EvidenceRef, EvidenceStatus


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


class FactorComment(BaseModel):
    """The LLM's comment on one risk factor that Python applied."""

    # Must be the ID of a factor Python applied, for example "RF-01".
    factor_id: str
    comment: str


class ProposedConsideration(BaseModel):
    """Something the rules do not score that the LLM thinks matters.

    For example "the at-fault accident is 35 months old and about to age out of
    the window", or rideshare use.
    """

    summary: str
    # Pointers to the fields that support it; Python checks every one.
    evidence: list[EvidenceRef]
    # The LLM's view that a human should look at this before a decision.
    warrants_human_review: bool


class RiskNarrative(BaseModel):
    """Everything the risk scoring LLM returns. There is deliberately no score."""

    # Explains how the score was built, naming the factor IDs.
    explanation: str
    factor_commentary: list[FactorComment]
    considerations: list[ProposedConsideration]


class Consideration(BaseModel):
    """A consideration from the LLM, after Python has checked its evidence.

    It never changes the score, whatever its status. An unverified one is kept
    and shown flagged.
    """

    # A stable ID such as "CN-01", so the Recommendation agent can cite it.
    consideration_id: str
    summary: str
    evidence: list[EvidenceRef]
    evidence_status: EvidenceStatus
    warrants_human_review: bool


class RiskAssessment(BaseModel):
    """The score and exactly how it was built.

    The last four fields come from the LLM step. They have defaults so that the
    Python half (score_facts) can build a result before the LLM step runs; the
    agent always sets them. Pydantic copies a [] default for every new object, so
    results never share one list.
    """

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
    # None when the LLM step did not run.
    explanation: str | None = None
    factor_commentary: list[FactorComment] = []
    considerations: list[Consideration] = []
    # One line per LLM item that failed a check, saying which item and why.
    rejected_llm_items: list[str] = []
