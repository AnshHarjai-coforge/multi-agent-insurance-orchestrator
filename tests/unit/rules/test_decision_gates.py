from src.rules.decision_gates import allowed_outcomes, evaluate_gates, reason_codes
from src.rules.scoring import band_for
from src.schemas.common import AgentName, Issue, IssueSeverity, IssueType
from src.schemas.enrichment import (
    Conflict,
    ConflictSeverity,
    ConflictType,
    DataGap,
    EnrichmentResult,
)
from src.schemas.evidence import EvidenceStatus
from src.schemas.intake import IntakeResult, Processability
from src.schemas.recommendation import GateId, Outcome, ReasonCode
from src.schemas.risk import EligibilityHit, RiskAssessment, RiskFactor
from src.schemas.sources import SourceType
from tests.helpers import make_evidence_ref, make_fact, make_policy


def clean_intake():
    """Return an intake result with no issues and no facts."""
    return IntakeResult(
        application=None, processability=Processability.FULL, facts=[], issues=[]
    )


def clean_enrichment():
    """Return an enrichment result with no conflicts and no data gaps."""
    return EnrichmentResult(
        lookups=[], source_snapshots={}, record_facts=[], conflicts=[], data_gaps=[]
    )


def make_hit(rule_id, status=EvidenceStatus.VERIFIED):
    """Return a matched knockout or refer rule."""
    return EligibilityHit(
        rule_id=rule_id,
        label=rule_id,
        input_fact_ids=["R-001"],
        evidence=[make_evidence_ref()],
        evidence_status=status,
    )


def risk_with(score, knockouts=None, referrals=None):
    """Return a risk assessment with this score and its band."""
    if knockouts is None:
        knockouts = []
    if referrals is None:
        referrals = []
    return RiskAssessment(
        score=score,
        band=band_for(score, make_policy().bands),
        base_points=20,
        factors=[],
        knockouts=knockouts,
        referrals=referrals,
        missing_inputs=[],
        policy_version="test",
    )


def make_conflict(severity):
    """Return one conflict of the given severity."""
    return Conflict(
        conflict_id="CF-01",
        conflict_type=ConflictType.UNDISCLOSED_ACCIDENT,
        severity=severity,
        description="test",
        evidence=[make_evidence_ref()],
        evidence_status=EvidenceStatus.VERIFIED,
    )


def gate_ids(intake, enrichment, risk):
    """Return the IDs of the gates that fire."""
    ids = []
    for gate in evaluate_gates(intake, enrichment, risk, make_policy()):
        ids.append(gate.gate_id)
    return ids


def outcomes(intake, enrichment, risk, policy=None):
    """Return the allowed outcomes for these results."""
    if policy is None:
        policy = make_policy()
    gates = evaluate_gates(intake, enrichment, risk, policy)
    return allowed_outcomes(gates, risk, policy.gates)


# --- each gate fires on minimal inputs ---


def test_no_gate_fires_for_a_clean_low_score():
    assert gate_ids(clean_intake(), clean_enrichment(), risk_with(10)) == []


def test_g1_fires_on_a_critical_issue():
    intake = clean_intake()
    intake.issues.append(
        Issue(
            issue_id="I-001",
            agent=AgentName.INTAKE,
            issue_type=IssueType.MISSING,
            severity=IssueSeverity.CRITICAL,
            field_path="/applicant/date_of_birth",
            message="field is missing",
            evidence=[],
        )
    )

    assert gate_ids(intake, clean_enrichment(), risk_with(10)) == [GateId.G1]


def test_g1_ignores_a_medium_issue():
    intake = clean_intake()
    intake.issues.append(
        Issue(
            issue_id="I-001",
            agent=AgentName.INTAKE,
            issue_type=IssueType.INVALID_FORMAT,
            severity=IssueSeverity.MEDIUM,
            field_path="/vehicle/annual_mileage",
            message="test",
            evidence=[],
        )
    )

    assert gate_ids(intake, clean_enrichment(), risk_with(10)) == []


def test_g2_fires_when_risk_is_missing():
    assert gate_ids(clean_intake(), clean_enrichment(), None) == [GateId.G2]


def test_g2_fires_when_enrichment_is_missing():
    assert gate_ids(clean_intake(), None, risk_with(10)) == [GateId.G2]


def test_g3_fires_on_a_high_conflict():
    enrichment = clean_enrichment()
    enrichment.conflicts.append(make_conflict(ConflictSeverity.HIGH))

    assert gate_ids(clean_intake(), enrichment, risk_with(10)) == [GateId.G3]


def test_g3_ignores_a_medium_conflict():
    enrichment = clean_enrichment()
    enrichment.conflicts.append(make_conflict(ConflictSeverity.MEDIUM))

    assert gate_ids(clean_intake(), enrichment, risk_with(10)) == []


def test_g4_fires_on_a_high_data_gap():
    enrichment = clean_enrichment()
    enrichment.data_gaps.append(
        DataGap(
            gap_id="DG-01",
            source_type=SourceType.MVR,
            severity=IssueSeverity.HIGH,
            reason="no record found",
        )
    )

    assert gate_ids(clean_intake(), enrichment, risk_with(10)) == [GateId.G4]


def test_g4_fires_on_an_unverified_factor():
    risk = risk_with(10)
    risk.factors.append(
        RiskFactor(
            factor_id="RF-01",
            rule_id="R-ACCIDENT-AT-FAULT",
            label="test",
            points=12,
            input_fact_ids=["R-001"],
            evidence=[make_evidence_ref()],
            evidence_status=EvidenceStatus.UNVERIFIED,
        )
    )

    assert gate_ids(clean_intake(), clean_enrichment(), risk) == [GateId.G4]


def test_g5_fires_on_a_borderline_score():
    assert gate_ids(clean_intake(), clean_enrichment(), risk_with(38)) == [GateId.G5]


def test_g6_fires_in_the_refer_band():
    assert gate_ids(clean_intake(), clean_enrichment(), risk_with(53)) == [GateId.G6]


def test_g7_fires_on_a_verified_commercial_use_fact():
    intake = clean_intake()
    intake.facts.append(make_fact("commercial_use_indicated", True, fact_id="F-014"))

    assert gate_ids(intake, clean_enrichment(), risk_with(10)) == [GateId.G7]


def test_g7_ignores_an_unverified_commercial_use_fact():
    intake = clean_intake()
    fact = make_fact("commercial_use_indicated", True, status=EvidenceStatus.UNVERIFIED)
    intake.facts.append(fact)

    assert gate_ids(intake, clean_enrichment(), risk_with(10)) == []


def test_g8_fires_on_a_knockout():
    risk = risk_with(35, knockouts=[make_hit("K-DUI-60M")])

    assert gate_ids(clean_intake(), clean_enrichment(), risk) == [GateId.G8]


def test_g9_fires_on_a_refer_rule():
    risk = risk_with(10, referrals=[make_hit("F-LICENSE-EXPIRED")])

    assert gate_ids(clean_intake(), clean_enrichment(), risk) == [GateId.G9]


# --- allowed outcomes and precedence ---


def test_approve_band_allows_approve_or_refer():
    result = outcomes(clean_intake(), clean_enrichment(), risk_with(10))

    assert result == [Outcome.APPROVE, Outcome.REFER]


def test_deny_band_allows_deny_or_refer():
    result = outcomes(clean_intake(), clean_enrichment(), risk_with(90))

    assert result == [Outcome.DENY, Outcome.REFER]


def test_refer_band_allows_only_refer():
    result = outcomes(clean_intake(), clean_enrichment(), risk_with(53))

    assert result == [Outcome.REFER]


def test_missing_risk_allows_only_refer():
    result = outcomes(clean_intake(), clean_enrichment(), None)

    assert result == [Outcome.REFER]


def test_knockout_allows_deny_whatever_the_low_score():
    risk = risk_with(10, knockouts=[make_hit("K-DUI-60M")])

    result = outcomes(clean_intake(), clean_enrichment(), risk)

    assert result == [Outcome.DENY, Outcome.REFER]


def test_knockout_beats_a_refer_band_score():
    risk = risk_with(53, knockouts=[make_hit("K-DUI-60M")])

    result = outcomes(clean_intake(), clean_enrichment(), risk)

    assert result == [Outcome.DENY, Outcome.REFER]


def test_conflict_beats_a_knockout():
    enrichment = clean_enrichment()
    enrichment.conflicts.append(make_conflict(ConflictSeverity.HIGH))
    risk = risk_with(35, knockouts=[make_hit("K-DUI-60M")])

    result = outcomes(clean_intake(), enrichment, risk)

    assert result == [Outcome.REFER]


def test_refer_rule_beats_a_knockout():
    risk = risk_with(
        35,
        knockouts=[make_hit("K-DUI-60M")],
        referrals=[make_hit("F-LICENSE-EXPIRED")],
    )

    result = outcomes(clean_intake(), clean_enrichment(), risk)

    assert result == [Outcome.REFER]


def test_switching_off_automated_deny_leaves_only_refer():
    policy = make_policy()
    policy.gates.allow_automated_deny = False

    result = outcomes(clean_intake(), clean_enrichment(), risk_with(90), policy)

    assert result == [Outcome.REFER]


# --- reason codes ---


def test_reason_codes_list_every_fired_gate_in_order():
    enrichment = clean_enrichment()
    enrichment.conflicts.append(make_conflict(ConflictSeverity.HIGH))
    risk = risk_with(35, knockouts=[make_hit("K-DUI-60M")])
    gates = evaluate_gates(clean_intake(), enrichment, risk, make_policy())

    codes = reason_codes(gates, risk)

    assert codes == [ReasonCode.MATERIAL_CONFLICT, ReasonCode.KNOCKOUT]


def test_reason_code_is_the_band_when_no_gate_fires():
    risk = risk_with(90)

    codes = reason_codes([], risk)

    assert codes == [ReasonCode.DENY_BAND]


def test_reason_code_is_approve_band_for_a_clean_low_score():
    codes = reason_codes([], risk_with(10))

    assert codes == [ReasonCode.APPROVE_BAND]


def test_g4_fires_on_a_missing_scoring_input():
    risk = risk_with(10)
    risk.missing_inputs.append("has_prior_insurance")

    gates = evaluate_gates(clean_intake(), clean_enrichment(), risk, make_policy())

    assert gates[0].gate_id == GateId.G4
    assert gates[0].detail == "missing scoring inputs: has_prior_insurance"


def test_missing_scoring_input_allows_only_refer():
    risk = risk_with(10)
    risk.missing_inputs.append("annual_mileage")

    result = outcomes(clean_intake(), clean_enrichment(), risk)

    assert result == [Outcome.REFER]
