"""What the Recommendation agent produces (PRD F.4), and what its LLM returns.

RecommendationDraft is the LLM's proposal. Python checks it against the gates and
the evidence before any of it reaches Recommendation, the accepted output.
"""

from enum import StrEnum

from pydantic import BaseModel

from src.schemas.evidence import EvidenceRef, EvidenceStatus


class Outcome(StrEnum):
    """The three possible system decisions. REFER means "send to a human"."""

    APPROVE = "APPROVE"
    DENY = "DENY"
    REFER = "REFER"


class GateId(StrEnum):
    """The decision gates, checked in Python before the LLM drafts anything."""

    G1 = "G1"  # critical data missing or invalid
    G2 = "G2"  # an earlier agent did not finish
    G3 = "G3"  # a HIGH conflict is unresolved
    G4 = "G4"  # not enough evidence
    G5 = "G5"  # score too close to a band edge
    G6 = "G6"  # score in the refer band
    G7 = "G7"  # out of appetite, for example rideshare use
    G8 = "G8"  # a verified knockout
    G9 = "G9"  # the license needs a human look


class ReasonCode(StrEnum):
    """Why a case ended the way it did. Shown to the human reviewer."""

    CRITICAL_DATA_MISSING = "CRITICAL_DATA_MISSING"
    UPSTREAM_INCOMPLETE = "UPSTREAM_INCOMPLETE"
    MATERIAL_CONFLICT = "MATERIAL_CONFLICT"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    BORDERLINE_SCORE = "BORDERLINE_SCORE"
    REFER_BAND = "REFER_BAND"
    OUT_OF_APPETITE = "OUT_OF_APPETITE"
    KNOCKOUT = "KNOCKOUT"
    LICENSE_NEEDS_REVIEW = "LICENSE_NEEDS_REVIEW"
    APPROVE_BAND = "APPROVE_BAND"
    DENY_BAND = "DENY_BAND"
    # The LLM proposed APPROVE or DENY without verified evidence, so Python
    # changed the outcome to REFER.
    EVIDENCE_INSUFFICIENT_FOR_DECISION = "EVIDENCE_INSUFFICIENT_FOR_DECISION"
    # The escalation reasons: the case never reached a normal recommendation.
    PIPELINE_FAILURE = "PIPELINE_FAILURE"
    INVALID_APPLICATION = "INVALID_APPLICATION"
    # The model declined to answer; a human looks at the case (ADR-0003).
    MODEL_REFUSAL = "MODEL_REFUSAL"


class GateResult(BaseModel):
    """A gate that fired, and why. Gates that did not fire are not stored."""

    gate_id: GateId
    reason_code: ReasonCode
    detail: str


class RecommendationDraft(BaseModel):
    """Everything the recommendation LLM returns: a proposal, not a decision."""

    # Must be one of the allowed outcomes it was shown; Python checks it.
    proposed_outcome: Outcome
    rationale: str
    # The IDs of the risk factors, findings and considerations that drove the
    # proposal, for example "RF-01", "FN-02" or "CN-01".
    key_factors: list[str]
    # Pointers to the fields that support the proposal; Python checks every one.
    cited_evidence: list[EvidenceRef]
    unresolved_issues: list[str]
    limitations: list[str]
    reviewer_checklist: list[str]


class Recommendation(BaseModel):
    """The system recommendation, the gates behind it, and the checked LLM draft."""

    outcome: Outcome
    # The outcomes the gates allow. The LLM must choose inside this set.
    allowed_outcomes: list[Outcome]
    gates_fired: list[GateResult]
    reason_codes: list[ReasonCode]
    # What the LLM proposed, kept so an override is visible.
    llm_proposed_outcome: Outcome
    # Why Python changed the proposal to REFER; None when the proposal stood.
    override_reason: str | None
    rationale: str
    # Only IDs of items that exist. Each item's evidence status is on the item.
    key_factors: list[str]
    cited_evidence: list[EvidenceRef]
    # VERIFIED only when every cited pointer passed its check.
    cited_evidence_status: EvidenceStatus
    unresolved_issues: list[str]
    limitations: list[str]
    reviewer_checklist: list[str]
    # One line per LLM item that failed a check, saying which item and why.
    rejected_llm_items: list[str]
