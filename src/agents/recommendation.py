"""The Recommendation agent (PRD F.4): the Python gates, then one LLM draft.

Python checks the decision gates first, which fixes the outcomes allowed. The LLM
then proposes one of them and drafts the rationale and the reviewer checklist.
Python has the last word: a proposal outside the allowed set becomes REFER, and so
does an APPROVE or DENY without verified evidence, so the LLM can only ever make a
decision more cautious.
"""

from pydantic import JsonValue

from src.agents.privacy import ask_privately
from src.agents.prompts import RECOMMENDATION_SYSTEM_PROMPT
from src.agents.risk_scoring import evidence_text, fact_lines, score_lines
from src.config import Effort
from src.evidence.source_store import SourceStore
from src.evidence.validator import check_refs, evidence_status
from src.llm.client import LLMClient
from src.rules.decision_gates import allowed_outcomes, evaluate_gates, reason_codes
from src.rules.policy import Bands, UnderwritingPolicy
from src.schemas.common import AgentName, Fact, Issue
from src.schemas.enrichment import (
    Conflict,
    ConflictNote,
    DataGap,
    EnrichmentResult,
    Finding,
    GapNote,
)
from src.schemas.evidence import EvidenceRef, EvidenceStatus
from src.schemas.intake import IntakeResult
from src.schemas.recommendation import (
    GateResult,
    Outcome,
    ReasonCode,
    Recommendation,
    RecommendationDraft,
)
from src.schemas.risk import RiskAssessment


def recommendation_agent(
    raw_application: dict[str, JsonValue],
    intake: IntakeResult,
    enrichment: EnrichmentResult | None,
    risk: RiskAssessment | None,
    sources: SourceStore,
    policy: UnderwritingPolicy,
    llm: LLMClient,
    deployment: str,
    effort: Effort,
) -> Recommendation:
    """Check the gates, have the LLM draft a recommendation, then check the draft.

    A missing enrichment or risk result fires gate G2, which allows only REFER.
    The graph never sends such a case here; the gate is a safety net.

    Args:
        raw_application: the application as submitted; citations of the
            application are checked against it (PRD H.3).
        intake: the Intake agent's result.
        enrichment: the Enrichment agent's result, or None if it is missing.
        risk: the Risk scoring agent's result, or None if it is missing.
        sources: the outside records, so a citation of another applicant's
            record can be told apart from an unknown one.
        policy: the underwriting policy.
        llm: the client to ask; the agent sees only the LLMClient interface.
        deployment: the Foundry deployment to call; the caller picks it, because
            the last retry uses the other model (ADR-0005).
        effort: how hard the model should think.

    Raises:
        RetryableError: passed on from the LLM call, so the caller can retry.
        NonRetryableError: passed on from the LLM call, or "privacy" when a
            personal value could not be hidden from the model.
    """
    gates_fired = evaluate_gates(intake, enrichment, risk, policy)
    allowed = allowed_outcomes(gates_fired, risk, policy.gates)
    source_snapshots: dict[str, JsonValue] = {}
    if enrichment is not None:
        source_snapshots = enrichment.source_snapshots
    # Personal values in the prompt, including those inside record IDs and the
    # system's own text, are swapped for labels before the call and back after
    # it, so the model never sees them (ADR-0006).
    documents: list[JsonValue] = [raw_application]
    for record_id in source_snapshots:
        documents.append(source_snapshots[record_id])
    draft = ask_privately(
        llm,
        AgentName.RECOMMENDATION,
        deployment,
        effort,
        RECOMMENDATION_SYSTEM_PROMPT,
        build_user_prompt(intake, enrichment, risk, gates_fired, allowed, policy.bands),
        RecommendationDraft,
        documents,
    )
    problems = check_refs(
        draft.cited_evidence, raw_application, source_snapshots, sources
    )
    return accept_draft(
        draft,
        gates_fired,
        allowed,
        reason_codes(gates_fired, risk),
        enrichment,
        risk,
        problems,
    )


def gate_lines(gates_fired: list[GateResult], allowed: list[Outcome]) -> list[str]:
    """List the allowed outcomes and every gate that fired, one per line."""
    lines = [f"Allowed outcomes: {', '.join(allowed)}", "", "Gates fired:"]
    for gate in gates_fired:
        lines.append(f"- {gate.gate_id} {gate.reason_code}: {gate.detail}")
    if not gates_fired:
        lines.append("- none")
    return lines


def issue_lines(issues: list[Issue]) -> list[str]:
    """List the intake issues, one per line, with the field each is about."""
    lines = ["Issues found at intake:"]
    for issue in issues:
        label = f"{issue.issue_id} ({issue.severity}, {issue.issue_type})"
        lines.append(f"- {label} {issue.field_path}: {issue.message}")
    if not issues:
        lines.append("- none")
    return lines


def finding_lines(findings: list[Finding]) -> list[str]:
    """List the findings, one per line, with their status and evidence."""
    lines = ["Findings from the records:"]
    for finding in findings:
        label = (
            f"{finding.finding_id} [{finding.evidence_status}; "
            f"{finding.direction}; {finding.materiality}]"
        )
        evidence = evidence_text(finding.evidence)
        lines.append(f"- {label} {finding.summary} (evidence: {evidence})")
    if not findings:
        lines.append("- none")
    return lines


def conflict_lines(conflicts: list[Conflict], notes: list[ConflictNote]) -> list[str]:
    """List the conflicts, one per line, each followed by its note if it has one."""
    lines = ["Conflicts found by the system (still open; a human decides):"]
    for conflict in conflicts:
        label = (
            f"{conflict.conflict_id} ({conflict.severity}, {conflict.conflict_type})"
        )
        evidence = evidence_text(conflict.evidence)
        lines.append(f"- {label}: {conflict.description} (evidence: {evidence})")
        for note in notes:
            if note.conflict_id == conflict.conflict_id:
                lines.append(f"  Possible explanations: {note.possible_explanations}")
                lines.append(f"  What to verify: {note.what_to_verify}")
    if not conflicts:
        lines.append("- none")
    return lines


def gap_lines(data_gaps: list[DataGap], notes: list[GapNote]) -> list[str]:
    """List the data gaps, one per line, each followed by its note if it has one."""
    lines = ["Data gaps found by the system:"]
    for gap in data_gaps:
        lines.append(
            f"- {gap.gap_id} ({gap.severity}, {gap.source_type}): {gap.reason}"
        )
        for note in notes:
            if note.gap_id == gap.gap_id:
                lines.append(f"  Impact: {note.impact}")
    if not data_gaps:
        lines.append("- none")
    return lines


def risk_lines(risk: RiskAssessment, bands: Bands) -> list[str]:
    """Describe the score, its explanation and the considerations."""
    lines = score_lines(risk, bands)
    lines.append("")
    lines.append(f"Score explanation: {risk.explanation}")
    lines.append("")
    lines.append("Considerations the rules do not score:")
    for consideration in risk.considerations:
        review = "no"
        if consideration.warrants_human_review:
            review = "yes"
        label = (
            f"{consideration.consideration_id} "
            f"[{consideration.evidence_status}; human review: {review}]"
        )
        evidence = evidence_text(consideration.evidence)
        lines.append(f"- {label} {consideration.summary} (evidence: {evidence})")
    if not risk.considerations:
        lines.append("- none")
    return lines


def build_user_prompt(
    intake: IntakeResult,
    enrichment: EnrichmentResult | None,
    risk: RiskAssessment | None,
    gates_fired: list[GateResult],
    allowed: list[Outcome],
    bands: Bands,
) -> str:
    """Build the user message: the gates, then everything the earlier agents found.

    Records are not shown whole: every item carries its evidence pointers, and
    the model cites from those, which keeps the prompt small.
    """
    facts: list[Fact] = list(intake.facts)
    if enrichment is not None:
        facts = facts + enrichment.record_facts
    lines = gate_lines(gates_fired, allowed)
    lines.append("")
    lines.append("Facts the system worked out:")
    lines = lines + fact_lines(facts)
    lines.append("")
    lines = lines + issue_lines(intake.issues)
    lines.append("")
    if enrichment is None:
        lines.append("Enrichment did not run.")
    else:
        lines = lines + finding_lines(enrichment.findings)
        lines.append("")
        lines = lines + conflict_lines(enrichment.conflicts, enrichment.conflict_notes)
        lines.append("")
        lines = lines + gap_lines(enrichment.data_gaps, enrichment.gap_notes)
    lines.append("")
    if risk is None:
        lines.append("Risk scoring did not run.")
    else:
        lines = lines + risk_lines(risk, bands)
    return "\n".join(lines)


def known_item_ids(
    enrichment: EnrichmentResult | None, risk: RiskAssessment | None
) -> list[str]:
    """Return the IDs a key factor may name: risk factors, findings, considerations."""
    ids = []
    if risk is not None:
        for factor in risk.factors:
            ids.append(factor.factor_id)
        for consideration in risk.considerations:
            ids.append(consideration.consideration_id)
    if enrichment is not None:
        for finding in enrichment.findings:
            ids.append(finding.finding_id)
    return ids


def accept_key_factors(
    item_ids: list[str], known_ids: list[str], rejected: list[str]
) -> list[str]:
    """Keep each key factor that names a known item once; record why others drop."""
    accepted: list[str] = []
    for item_id in item_ids:
        if item_id not in known_ids:
            rejected.append(
                f"key factor {item_id}: no such factor, finding or consideration"
            )
        elif item_id in accepted:
            rejected.append(f"key factor {item_id}: already listed")
        else:
            accepted.append(item_id)
    return accepted


def key_factor_evidence(
    key_factors: list[str],
    enrichment: EnrichmentResult | None,
    risk: RiskAssessment | None,
) -> list[EvidenceRef]:
    """Return the evidence pointers of the verified items the key factors name.

    A risk factor is always verified, because Python built it from verified
    facts. A finding or consideration counts only when every pointer of it
    passed its check.
    """
    refs: list[EvidenceRef] = []
    if risk is not None:
        for factor in risk.factors:
            if factor.factor_id in key_factors:
                refs = refs + factor.evidence
        for consideration in risk.considerations:
            named = consideration.consideration_id in key_factors
            if named and consideration.evidence_status == EvidenceStatus.VERIFIED:
                refs = refs + consideration.evidence
    if enrichment is not None:
        for finding in enrichment.findings:
            named = finding.finding_id in key_factors
            if named and finding.evidence_status == EvidenceStatus.VERIFIED:
                refs = refs + finding.evidence
    return refs


def backs(citation: EvidenceRef, pointer: EvidenceRef) -> bool:
    """Say whether a citation points at the same field as a pointer, or inside it.

    "/violations/0/acd_code" is inside "/violations/0", so it backs that pointer.
    """
    if citation.source_id != pointer.source_id:
        return False
    if citation.field_path == pointer.field_path:
        return True
    return citation.field_path.startswith(pointer.field_path + "/")


def cites_key_factor_evidence(
    cited: list[EvidenceRef], key_evidence: list[EvidenceRef]
) -> bool:
    """Say whether at least one citation backs the evidence of a key factor."""
    for citation in cited:
        for pointer in key_evidence:
            if backs(citation, pointer):
                return True
    return False


def not_allowed_reason(proposed: Outcome, allowed: list[Outcome]) -> str | None:
    """Say why a proposal is outside the allowed outcomes, or None if it is inside."""
    if proposed in allowed:
        return None
    return f"{proposed} is not allowed by the gates (allowed: {', '.join(allowed)})"


def unsupported_reason(
    proposed: Outcome, cited_status: EvidenceStatus, backed: bool
) -> str | None:
    """Say why an APPROVE or DENY lacks verified support, or None if it has it.

    Supported means every citation passed its check (and there is at least
    one), and at least one of them backs a key factor (PRD F.4). REFER needs no
    evidence: sending a case to a human is always safe.

    Args:
        proposed: the outcome the LLM proposed.
        cited_status: the evidence status of all the citations together.
        backed: whether a citation backs the evidence of a key factor.
    """
    if proposed == Outcome.REFER:
        return None
    if cited_status != EvidenceStatus.VERIFIED:
        return (
            f"{proposed} is not backed by verified evidence "
            f"(cited evidence: {cited_status})"
        )
    if not backed:
        return f"{proposed} cites no evidence behind its key factors"
    return None


def accept_draft(
    draft: RecommendationDraft,
    gates_fired: list[GateResult],
    allowed: list[Outcome],
    codes: list[ReasonCode],
    enrichment: EnrichmentResult | None,
    risk: RiskAssessment | None,
    problems: list[str],
) -> Recommendation:
    """Turn the checked draft into the recommendation, overriding it if needed.

    Args:
        draft: the LLM's draft.
        gates_fired: the gates Python found.
        allowed: the outcomes the gates allow.
        codes: the reason codes from the gates.
        enrichment: the Enrichment result, for the findings key factors name.
        risk: the Risk scoring result, for the factors and considerations.
        problems: one line per cited pointer that failed its check.
    """
    rejected: list[str] = []
    for problem in problems:
        rejected.append(f"cited evidence: {problem}")
    known_ids = known_item_ids(enrichment, risk)
    key_factors = accept_key_factors(draft.key_factors, known_ids, rejected)
    cited_status = evidence_status(draft.cited_evidence, problems)
    key_evidence = key_factor_evidence(key_factors, enrichment, risk)
    backed = cites_key_factor_evidence(draft.cited_evidence, key_evidence)
    reason_list = list(codes)
    override_reason = not_allowed_reason(draft.proposed_outcome, allowed)
    if override_reason is None:
        override_reason = unsupported_reason(
            draft.proposed_outcome, cited_status, backed
        )
        if override_reason is not None:
            reason_list.append(ReasonCode.EVIDENCE_INSUFFICIENT_FOR_DECISION)
    outcome = draft.proposed_outcome
    # REFER is always allowed, and moving towards it is the only safe change.
    if override_reason is not None:
        outcome = Outcome.REFER
    return Recommendation(
        outcome=outcome,
        allowed_outcomes=allowed,
        gates_fired=gates_fired,
        reason_codes=reason_list,
        llm_proposed_outcome=draft.proposed_outcome,
        override_reason=override_reason,
        rationale=draft.rationale,
        key_factors=key_factors,
        cited_evidence=draft.cited_evidence,
        cited_evidence_status=cited_status,
        unresolved_issues=draft.unresolved_issues,
        limitations=draft.limitations,
        reviewer_checklist=draft.reviewer_checklist,
        rejected_llm_items=rejected,
    )
