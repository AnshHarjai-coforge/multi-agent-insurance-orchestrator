"""What the Recommendation agent produces (PRD F.4).

Only the parts Python produces are here: the decision gates and the outcomes they
allow. The parts the LLM adds (its proposed outcome, rationale, cited evidence and
reviewer checklist) come in Phase 4.
"""

from enum import StrEnum

from pydantic import BaseModel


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
    # The escalation reasons: the case never reached a normal recommendation.
    PIPELINE_FAILURE = "PIPELINE_FAILURE"
    INVALID_APPLICATION = "INVALID_APPLICATION"


class GateResult(BaseModel):
    """A gate that fired, and why. Gates that did not fire are not stored."""

    gate_id: GateId
    reason_code: ReasonCode
    detail: str


class Recommendation(BaseModel):
    """The system recommendation and the gates behind it."""

    outcome: Outcome
    # The outcomes the gates allow. The LLM must choose inside this set.
    allowed_outcomes: list[Outcome]
    gates_fired: list[GateResult]
    reason_codes: list[ReasonCode]
