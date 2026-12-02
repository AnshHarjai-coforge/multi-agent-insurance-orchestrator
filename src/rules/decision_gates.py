"""The decision gates: which outcomes the system may choose for a case (PRD F.4).

Python checks the gates before the LLM drafts anything. The LLM may then only pick
from the allowed outcomes, so text in an application can never force an APPROVE or
a DENY.
"""

from src.rules.policy import GateRules, UnderwritingPolicy
from src.rules.scoring import is_borderline
from src.schemas.common import IssueSeverity
from src.schemas.enrichment import ConflictSeverity, EnrichmentResult
from src.schemas.evidence import EvidenceStatus
from src.schemas.intake import IntakeResult
from src.schemas.recommendation import GateId, GateResult, Outcome, ReasonCode
from src.schemas.risk import RiskAssessment, RiskBand

# Any of these gates leaves only REFER, whatever the score or knockouts say.
REFER_ONLY_GATES = [
    GateId.G1,
    GateId.G2,
    GateId.G3,
    GateId.G4,
    GateId.G7,
    GateId.G9,
]


def critical_data_gate(intake: IntakeResult) -> GateResult | None:
    """G1: a critical field is missing or invalid."""
    paths = []
    for issue in intake.issues:
        if issue.severity == IssueSeverity.CRITICAL and issue.field_path is not None:
            paths.append(issue.field_path)
    if not paths:
        return None
    detail = "critical fields missing or invalid: " + ", ".join(paths)
    return GateResult(
        gate_id=GateId.G1, reason_code=ReasonCode.CRITICAL_DATA_MISSING, detail=detail
    )


def upstream_gate(
    enrichment: EnrichmentResult | None, risk: RiskAssessment | None
) -> GateResult | None:
    """G2: an earlier agent's result is missing. A safety net; it should never fire."""
    missing = []
    if enrichment is None:
        missing.append("enrichment")
    if risk is None:
        missing.append("risk scoring")
    if not missing:
        return None
    detail = "no result from: " + ", ".join(missing)
    return GateResult(
        gate_id=GateId.G2, reason_code=ReasonCode.UPSTREAM_INCOMPLETE, detail=detail
    )


def conflict_gate(enrichment: EnrichmentResult | None) -> GateResult | None:
    """G3: a HIGH conflict between the application and the records is unresolved."""
    if enrichment is None:
        return None
    conflict_ids = []
    for conflict in enrichment.conflicts:
        if conflict.severity == ConflictSeverity.HIGH:
            conflict_ids.append(conflict.conflict_id)
    if not conflict_ids:
        return None
    detail = "unresolved HIGH conflicts: " + ", ".join(conflict_ids)
    return GateResult(
        gate_id=GateId.G3, reason_code=ReasonCode.MATERIAL_CONFLICT, detail=detail
    )


def evidence_gate(
    enrichment: EnrichmentResult | None, risk: RiskAssessment | None
) -> GateResult | None:
    """G4: a required source gave no record, or a scoring input is missing.

    A missing input could hide risk points (a blank answer must never lower the
    score), so a case with one is never decided automatically.
    """
    problems = []
    if enrichment is not None:
        for gap in enrichment.data_gaps:
            if gap.severity == IssueSeverity.HIGH:
                problems.append(f"no {gap.source_type} record ({gap.reason})")
    if risk is not None and risk.missing_inputs:
        problems.append("missing scoring inputs: " + ", ".join(risk.missing_inputs))
    if risk is not None:
        for factor in risk.factors:
            if factor.evidence_status != EvidenceStatus.VERIFIED:
                problems.append(f"{factor.factor_id} is not verified")
        for knockout in risk.knockouts:
            if knockout.evidence_status != EvidenceStatus.VERIFIED:
                problems.append(f"{knockout.rule_id} is not verified")
    if not problems:
        return None
    return GateResult(
        gate_id=GateId.G4,
        reason_code=ReasonCode.INSUFFICIENT_EVIDENCE,
        detail="; ".join(problems),
    )


def borderline_gate(
    risk: RiskAssessment | None, policy: UnderwritingPolicy
) -> GateResult | None:
    """G5: the score is within the policy's margin of the refer band."""
    if risk is None or not is_borderline(risk.score, policy.bands):
        return None
    detail = (
        f"score {risk.score} is within {policy.bands.borderline_margin} points "
        "of the refer band"
    )
    return GateResult(
        gate_id=GateId.G5, reason_code=ReasonCode.BORDERLINE_SCORE, detail=detail
    )


def refer_band_gate(risk: RiskAssessment | None) -> GateResult | None:
    """G6: the score is in the refer band."""
    if risk is None or risk.band != RiskBand.REFER:
        return None
    return GateResult(
        gate_id=GateId.G6,
        reason_code=ReasonCode.REFER_BAND,
        detail=f"score {risk.score} is in the refer band",
    )


def appetite_gate(intake: IntakeResult, gates: GateRules) -> GateResult | None:
    """G7: a verified fact says the car is used in a way we do not insure."""
    fact_ids = []
    for fact in intake.facts:
        is_out_of_appetite = fact.name in gates.out_of_appetite_facts
        if (
            is_out_of_appetite
            and fact.value is True
            and fact.evidence_status == EvidenceStatus.VERIFIED
        ):
            fact_ids.append(fact.fact_id)
    if not fact_ids:
        return None
    detail = "out of appetite: " + ", ".join(fact_ids)
    return GateResult(
        gate_id=GateId.G7, reason_code=ReasonCode.OUT_OF_APPETITE, detail=detail
    )


def knockout_gate(risk: RiskAssessment | None) -> GateResult | None:
    """G8: a knockout rule matched, so DENY is allowed whatever the score."""
    if risk is None or not risk.knockouts:
        return None
    rule_ids = []
    for knockout in risk.knockouts:
        rule_ids.append(knockout.rule_id)
    return GateResult(
        gate_id=GateId.G8,
        reason_code=ReasonCode.KNOCKOUT,
        detail="knockouts: " + ", ".join(rule_ids),
    )


def license_gate(risk: RiskAssessment | None) -> GateResult | None:
    """G9: a refer rule matched, for example an expired license."""
    if risk is None or not risk.referrals:
        return None
    rule_ids = []
    for referral in risk.referrals:
        rule_ids.append(referral.rule_id)
    return GateResult(
        gate_id=GateId.G9,
        reason_code=ReasonCode.LICENSE_NEEDS_REVIEW,
        detail="refer rules: " + ", ".join(rule_ids),
    )


def evaluate_gates(
    intake: IntakeResult,
    enrichment: EnrichmentResult | None,
    risk: RiskAssessment | None,
    policy: UnderwritingPolicy,
) -> list[GateResult]:
    """Check every gate and return the ones that fired, in gate order (G1 to G9).

    Every fired gate is kept, even one that does not change the outcome, so the
    reviewer sees every reason.
    """
    checked = [
        critical_data_gate(intake),
        upstream_gate(enrichment, risk),
        conflict_gate(enrichment),
        evidence_gate(enrichment, risk),
        borderline_gate(risk, policy),
        refer_band_gate(risk),
        appetite_gate(intake, policy.gates),
        knockout_gate(risk),
        license_gate(risk),
    ]
    fired = []
    for gate in checked:
        if gate is not None:
            fired.append(gate)
    return fired


def allowed_outcomes(
    gates_fired: list[GateResult], risk: RiskAssessment | None, gates: GateRules
) -> list[Outcome]:
    """Return the outcomes the fired gates allow, applying the rules in order.

    1. G1, G2, G3, G4, G7 or G9: only REFER.
    2. Otherwise G8 (a knockout): DENY or REFER, whatever the score.
    3. Otherwise G5 or G6 (a borderline or refer-band score): only REFER.
    4. Otherwise the band: APPROVE or REFER, or DENY or REFER.
    The policy switch allow_automated_deny = false then removes DENY.
    """
    fired_ids = []
    for gate in gates_fired:
        fired_ids.append(gate.gate_id)
    outcomes = [Outcome.APPROVE, Outcome.REFER]
    refer_only = False
    for gate_id in REFER_ONLY_GATES:
        if gate_id in fired_ids:
            refer_only = True
    if refer_only or risk is None:
        outcomes = [Outcome.REFER]
    elif GateId.G8 in fired_ids:
        outcomes = [Outcome.DENY, Outcome.REFER]
    elif GateId.G5 in fired_ids or GateId.G6 in fired_ids:
        outcomes = [Outcome.REFER]
    elif risk.band == RiskBand.DENY:
        outcomes = [Outcome.DENY, Outcome.REFER]
    if not gates.allow_automated_deny and Outcome.DENY in outcomes:
        outcomes.remove(Outcome.DENY)
    return outcomes


def reason_codes(
    gates_fired: list[GateResult], risk: RiskAssessment | None
) -> list[ReasonCode]:
    """Return why the case is allowed what it is: the fired gates, or else the band."""
    codes = []
    for gate in gates_fired:
        codes.append(gate.reason_code)
    if not codes and risk is not None:
        if risk.band == RiskBand.DENY:
            codes.append(ReasonCode.DENY_BAND)
        else:
            codes.append(ReasonCode.APPROVE_BAND)
    return codes
