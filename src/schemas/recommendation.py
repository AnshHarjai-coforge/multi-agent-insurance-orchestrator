"""What the Recommendation agent produces (F.4)."""

from enum import StrEnum

from pydantic import BaseModel

from src.schemas.evidence import EvidenceRef, EvidenceStatus, VerifiedEvidence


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
    # APPROVE or DENY was proposed without verified evidence, so it became REFER.
    EVIDENCE_INSUFFICIENT_FOR_DECISION = "EVIDENCE_INSUFFICIENT_FOR_DECISION"
    # The policy switch allow_automated_deny is off, so DENY became REFER.
    AUTOMATED_DENY_DISABLED = "AUTOMATED_DENY_DISABLED"
    # The escalation reasons: the case never reached a normal recommendation.
    PIPELINE_FAILURE = "PIPELINE_FAILURE"
    INVALID_APPLICATION = "INVALID_APPLICATION"
    MODEL_REFUSAL = "MODEL_REFUSAL"


class GateResult(BaseModel):
    """Whether one gate fired, and why."""

    gate_id: GateId
    fired: bool
    reason_code: ReasonCode
    detail: str


class DecisionEnvelope(BaseModel):
    """The outcomes Python allows. The LLM must choose inside this set."""

    allowed_outcomes: list[Outcome]
    # Used when the LLM proposes an outcome that is not allowed.
    default_outcome: Outcome
    gate_results: list[GateResult]
    reason_codes: list[ReasonCode]


class KeyFactor(BaseModel):
    """A factor, finding or consideration the recommendation rests on."""

    # The ID of the factor, finding or consideration, for example "RF-04".
    ref_id: str
    summary: str
    evidence: list[EvidenceRef]
    evidence_status: EvidenceStatus


class Recommendation(BaseModel):
    """The final system recommendation, with everything a human needs to review it."""

    outcome: Outcome
    envelope: DecisionEnvelope
    # What the LLM proposed before the checks; None if it never answered.
    llm_proposed_outcome: Outcome | None
    overridden: bool
    override_reason: str | None
    rationale: str
    key_factors: list[KeyFactor]
    cited_evidence: list[VerifiedEvidence]
    unresolved_issues: list[str]
    limitations: list[str]
    reviewer_checklist: list[str]
    reason_codes: list[ReasonCode]
