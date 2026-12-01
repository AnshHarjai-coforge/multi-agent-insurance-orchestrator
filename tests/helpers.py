"""Small, explicit builders for test data. Each returns a fresh object every call."""

from src.config import PROJECT_ROOT
from src.schemas.common import AgentName, Issue, IssueSeverity, IssueType
from src.schemas.enrichment import (
    Conflict,
    ConflictSeverity,
    ConflictType,
    EnrichmentResult,
    Lookup,
    LookupStatus,
    RecordFact,
)
from src.schemas.evidence import (
    EvidenceRef,
    EvidenceReport,
    EvidenceStatus,
    RefStatus,
    VerifiedEvidence,
)
from src.schemas.intake import (
    ExtractedFact,
    FactOrigin,
    IntakeResult,
    LlmStatus,
    Processability,
)
from src.schemas.recommendation import (
    DecisionEnvelope,
    GateId,
    GateResult,
    Outcome,
    ReasonCode,
    Recommendation,
)
from src.schemas.risk import (
    FactorDirection,
    RiskAssessment,
    RiskBand,
    RiskFactor,
)
from src.schemas.sources import SourceType

# Fixed paths into the repo, so tests never depend on a local .env file.
POLICY_PATH = PROJECT_ROOT / "data/policy/underwriting_policy.toml"
SYNTHETIC_DIR = PROJECT_ROOT / "data/synthetic"


def minimal_raw_application() -> dict:
    """Return the smallest application payload that is structurally valid."""
    return {
        "application_id": "APP-9001",
        "submitted_at": "2026-11-02T14:05:00Z",
        "product": "personal_auto",
        "applicant": {},
        "vehicle": {},
    }


def make_evidence_ref() -> EvidenceRef:
    """Return an evidence reference to a claims record field."""
    return EvidenceRef(source_id="CLM-88213", field_path="/claims/0/fault")


def make_intake_result() -> IntakeResult:
    """Return a PARTIAL intake result with one fact and one missing-field issue."""
    fact = ExtractedFact(
        fact_id="F-001",
        name="annual_mileage",
        value=12000,
        origin=FactOrigin.DETERMINISTIC,
        confidence=None,
        evidence=[
            EvidenceRef(source_id="APP-9001", field_path="/vehicle/annual_mileage")
        ],
        evidence_status=EvidenceStatus.VERIFIED,
    )
    issue = Issue(
        issue_id="I-001",
        agent=AgentName.INTAKE,
        issue_type=IssueType.MISSING,
        severity=IssueSeverity.CRITICAL,
        field_path="/applicant/date_of_birth",
        message="Date of birth is missing.",
        evidence=[],
    )
    return IntakeResult(
        application=None,
        processability=Processability.PARTIAL,
        facts=[fact],
        issues=[issue],
        clarification_questions=["What is your date of birth?"],
        rejected_llm_items=[],
        llm_status=LlmStatus.COMPLETED,
        llm_skip_reason=None,
        summary="Date of birth missing.",
    )


def make_enrichment_result() -> EnrichmentResult:
    """Return an enrichment result with one claims hit, one fact and one conflict."""
    lookup = Lookup(
        source_type=SourceType.CLAIMS,
        lookup_key={"license_number": "RE447192", "date_of_birth": "1991-06-03"},
        status=LookupStatus.HIT,
        record_id="CLM-88213",
    )
    fact = RecordFact(
        fact_id="R-003",
        name="at_fault_accidents",
        value=1,
        evidence=[make_evidence_ref()],
        evidence_status=EvidenceStatus.VERIFIED,
    )
    conflict = Conflict(
        conflict_id="CF-01",
        conflict_type=ConflictType.UNDISCLOSED_ACCIDENT,
        severity=ConflictSeverity.HIGH,
        description="Disclosed 0 accidents; claims history shows 1 at fault.",
        evidence=[make_evidence_ref()],
        evidence_status=EvidenceStatus.VERIFIED,
        llm_explanation=None,
        what_to_verify=[],
    )
    checked = VerifiedEvidence(
        ref=make_evidence_ref(),
        source_type=SourceType.CLAIMS,
        status=RefStatus.VALID,
        resolved_value="AF",
    )
    return EnrichmentResult(
        lookups=[lookup],
        source_snapshots={"CLM-88213": {"record_id": "CLM-88213", "claims": []}},
        record_facts=[fact],
        conflicts=[conflict],
        data_gaps=[],
        findings=[],
        evidence_report=EvidenceReport(checked=[checked]),
    )


def make_risk_assessment() -> RiskAssessment:
    """Return a risk assessment of 32 points with one at-fault accident factor."""
    factor = RiskFactor(
        factor_id="RF-01",
        rule_id="R-ACCIDENT-AT-FAULT",
        label="At-fault accident in the last 36 months",
        points=12,
        direction=FactorDirection.INCREASES,
        input_fact_ids=["R-003"],
        evidence=[make_evidence_ref()],
        evidence_status=EvidenceStatus.VERIFIED,
    )
    return RiskAssessment(
        score=32,
        band=RiskBand.APPROVE,
        base_points=20,
        factors=[factor],
        knockouts=[],
        referrals=[],
        missing_inputs=[],
        policy_version="2026.12-illustrative",
        explanation="One at-fault accident adds 12 points.",
        factor_commentary=[],
        considerations=[],
        rejected_llm_items=[],
    )


def make_recommendation() -> Recommendation:
    """Return a REFER recommendation where a HIGH conflict fired gate G3."""
    gate = GateResult(
        gate_id=GateId.G3,
        fired=True,
        reason_code=ReasonCode.MATERIAL_CONFLICT,
        detail="CF-01 is unresolved.",
    )
    envelope = DecisionEnvelope(
        allowed_outcomes=[Outcome.REFER],
        default_outcome=Outcome.REFER,
        gate_results=[gate],
        reason_codes=[ReasonCode.MATERIAL_CONFLICT],
    )
    return Recommendation(
        outcome=Outcome.REFER,
        envelope=envelope,
        llm_proposed_outcome=Outcome.APPROVE,
        overridden=True,
        override_reason="APPROVE is not allowed by the gates.",
        rationale="An undisclosed at-fault accident needs a human look.",
        key_factors=[],
        cited_evidence=[],
        unresolved_issues=["CF-01"],
        limitations=[],
        reviewer_checklist=["Ask the applicant about the 2025-09-14 collision."],
        reason_codes=[ReasonCode.MATERIAL_CONFLICT],
    )
