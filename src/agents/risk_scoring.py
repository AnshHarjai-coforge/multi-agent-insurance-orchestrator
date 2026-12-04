"""The Risk scoring agent (PRD F.3): the Python score, then one LLM explanation.

Python works out the score with the policy's rule table. The LLM is shown the
score and explains it, but its answer has no score field, so nothing it says can
change the number. Comments must name a factor Python applied, and every evidence
pointer in a consideration is checked; what fails is recorded in
rejected_llm_items with the reason.
"""

import json

from pydantic import JsonValue

from src.agents.enrichment import note_problem
from src.agents.privacy import ask_privately
from src.agents.prompts import RISK_SCORING_SYSTEM_PROMPT
from src.config import Effort
from src.evidence.source_store import SourceStore
from src.evidence.validator import check_refs, evidence_status
from src.llm.client import LLMClient
from src.rules.policy import Bands, HistoryRules, UnderwritingPolicy
from src.rules.scoring import score_facts
from src.schemas.common import AgentName, Fact
from src.schemas.enrichment import EnrichmentResult
from src.schemas.evidence import EvidenceRef
from src.schemas.intake import IntakeResult
from src.schemas.risk import (
    Consideration,
    EligibilityHit,
    FactorComment,
    ProposedConsideration,
    RiskAssessment,
    RiskFactor,
    RiskNarrative,
)


def risk_scoring_agent(
    raw_application: dict[str, JsonValue],
    intake: IntakeResult,
    enrichment: EnrichmentResult,
    sources: SourceStore,
    policy: UnderwritingPolicy,
    llm: LLMClient,
    deployment: str,
    effort: Effort,
) -> RiskAssessment:
    """Score the case with the rule table, then have the LLM explain the score.

    Args:
        raw_application: the application as submitted; citations of the
            application are checked against it (PRD H.3).
        intake: the Intake agent's result.
        enrichment: the Enrichment agent's result.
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
    # Only verified facts are scored. Where a disclosure and a record disagree,
    # the record's fact is the one the rules read, and the conflict stays open
    # for the gates.
    assessment = score_facts(intake.facts + enrichment.record_facts, policy)
    # Personal values in the prompt are swapped for labels before the call and
    # back after it, so the model never sees them (ADR-0006).
    documents: list[JsonValue] = [raw_application]
    for record_id in enrichment.source_snapshots:
        documents.append(enrichment.source_snapshots[record_id])
    narrative = ask_privately(
        llm,
        AgentName.RISK_SCORING,
        deployment,
        effort,
        RISK_SCORING_SYSTEM_PROMPT,
        build_user_prompt(intake, enrichment, assessment, policy.bands, policy.history),
        RiskNarrative,
        documents,
    )
    return accept_narrative(
        assessment, raw_application, enrichment.source_snapshots, sources, narrative
    )


def evidence_text(refs: list[EvidenceRef]) -> str:
    """Write evidence pointers on one line, for example "CLM-88213 /claims/0"."""
    if not refs:
        return "none"
    parts = []
    for ref in refs:
        part = f"{ref.source_id} {ref.field_path}"
        if ref.quote is not None:
            part = f'{part} quote "{ref.quote}"'
        parts.append(part)
    return "; ".join(parts)


def fact_lines(facts: list[Fact]) -> list[str]:
    """List the facts, one per line, with their IDs, values and evidence."""
    lines = []
    for fact in facts:
        value = json.dumps(fact.value, ensure_ascii=False)
        evidence = evidence_text(fact.evidence)
        lines.append(f"- {fact.fact_id} {fact.name} = {value} (evidence: {evidence})")
    return lines


def factor_lines(factors: list[RiskFactor]) -> list[str]:
    """List the risk factors, one per line, with points, input facts and evidence."""
    lines = []
    for factor in factors:
        facts = ", ".join(factor.input_fact_ids)
        evidence = evidence_text(factor.evidence)
        lines.append(
            f'- {factor.factor_id} {factor.rule_id} "{factor.label}": '
            f"{factor.points:+d} points, from {facts} (evidence: {evidence})"
        )
    if not factors:
        lines.append("- none")
    return lines


def hit_lines(hits: list[EligibilityHit]) -> list[str]:
    """List the knockout or refer rules that matched, one per line, with evidence."""
    lines = []
    for hit in hits:
        facts = ", ".join(hit.input_fact_ids)
        evidence = evidence_text(hit.evidence)
        lines.append(
            f'- {hit.rule_id} "{hit.label}", from {facts} (evidence: {evidence})'
        )
    if not hits:
        lines.append("- none")
    return lines


def score_lines(assessment: RiskAssessment, bands: Bands) -> list[str]:
    """Describe the score, the bands, the factors and the eligibility rules."""
    missing = "none"
    if assessment.missing_inputs:
        missing = ", ".join(assessment.missing_inputs)
    lines = [
        f"Score: {assessment.score} (band {assessment.band}), "
        f"from a base of {assessment.base_points}.",
        f"Bands: approve up to {bands.approve_max}, "
        f"refer {bands.approve_max + 1} to {bands.deny_min - 1}, "
        f"deny from {bands.deny_min}.",
        "",
        "Risk factors applied:",
    ]
    lines = lines + factor_lines(assessment.factors)
    lines.append("")
    # Neutral on purpose: the recommendation prompt reuses these lines, and only
    # the gates say which outcomes are allowed (a conflict can still force REFER).
    lines.append("Knockout rules matched (eligibility rules, apart from the score):")
    lines = lines + hit_lines(assessment.knockouts)
    lines.append("")
    lines.append("Refer rules matched (the case always goes to a human):")
    lines = lines + hit_lines(assessment.referrals)
    lines.append("")
    lines.append(f"Missing scoring inputs: {missing}")
    return lines


def window_lines(intake: IntakeResult, history: HistoryRules) -> list[str]:
    """Give the submission date, each lookback window and the smallest claim counted.

    Without them the model cannot tell an event the rules left out on purpose
    (older than its window) from one they missed, and it guessed (Phase 7).
    """
    submitted = "unknown"
    if intake.application is not None:
        submitted = intake.application.submitted_at.date().isoformat()
    return [
        f"The application was submitted on {submitted}. Events count only inside "
        "their lookback window, counted back from that date: "
        f"minor violations {history.minor_violation_months} months, "
        f"major violations {history.major_violation_months} months, "
        f"DUIs {history.dui_months} months, "
        f"at-fault accidents {history.at_fault_accident_months} months, "
        f"other paid claims {history.other_claim_months} months; claims that "
        f"paid ${history.min_claim_paid_usd:,} or less are not counted. "
        "An older event or a smaller claim is left out of the score on purpose, "
        "by policy."
    ]


def build_user_prompt(
    intake: IntakeResult,
    enrichment: EnrichmentResult,
    assessment: RiskAssessment,
    bands: Bands,
    history: HistoryRules,
) -> str:
    """Build the user message: statement, records, facts and how the score was built.

    The statement comes from the applicant, so it is wrapped in tags that the
    system prompt calls untrusted data.
    """
    statement = ""
    if intake.application is not None and intake.application.applicant_statement:
        statement = intake.application.applicant_statement
    # ensure_ascii=False keeps letters such as "é" as they are. The default writes
    # "é", which the privacy layer would not recognise as part of a name.
    records = json.dumps(enrichment.source_snapshots, indent=2, ensure_ascii=False)
    lines = window_lines(intake, history)
    lines.append("")
    lines.append("Facts the system worked out (the inputs to scoring):")
    lines = lines + fact_lines(intake.facts + enrichment.record_facts)
    lines.append("")
    lines = lines + score_lines(assessment, bands)
    return (
        f"<applicant_statement>\n{statement}\n</applicant_statement>\n\n"
        f"<source_records>\n{records}\n</source_records>\n\n" + "\n".join(lines)
    )


def accept_narrative(
    assessment: RiskAssessment,
    raw_application: dict[str, JsonValue],
    source_snapshots: dict[str, JsonValue],
    sources: SourceStore,
    narrative: RiskNarrative,
) -> RiskAssessment:
    """Add the checked LLM items to the Python score.

    The score, band, factors, knockouts, referrals and missing inputs are passed
    on unchanged: the LLM can only add an explanation, comments and
    considerations.
    """
    rejected: list[str] = []
    considerations: list[Consideration] = []
    for proposed in narrative.considerations:
        consideration_id = f"CN-{len(considerations) + 1:02d}"
        considerations.append(
            check_consideration(
                proposed,
                consideration_id,
                raw_application,
                source_snapshots,
                sources,
                rejected,
            )
        )
    return RiskAssessment(
        score=assessment.score,
        band=assessment.band,
        base_points=assessment.base_points,
        factors=assessment.factors,
        knockouts=assessment.knockouts,
        referrals=assessment.referrals,
        missing_inputs=assessment.missing_inputs,
        policy_version=assessment.policy_version,
        explanation=narrative.explanation,
        factor_commentary=accept_factor_comments(
            narrative.factor_commentary, assessment.factors, rejected
        ),
        considerations=considerations,
        rejected_llm_items=rejected,
    )


def check_consideration(
    proposed: ProposedConsideration,
    consideration_id: str,
    raw_application: dict[str, JsonValue],
    source_snapshots: dict[str, JsonValue],
    sources: SourceStore,
    rejected: list[str],
) -> Consideration:
    """Check every pointer of one consideration and give it its evidence status.

    A consideration with a bad pointer is kept, as UNVERIFIED, so a human still
    sees it; each bad pointer is recorded as a rejected line.
    """
    problems = check_refs(proposed.evidence, raw_application, source_snapshots, sources)
    for problem in problems:
        rejected.append(f"{consideration_id}: {problem}")
    return Consideration(
        consideration_id=consideration_id,
        summary=proposed.summary,
        evidence=proposed.evidence,
        evidence_status=evidence_status(proposed.evidence, problems),
        warrants_human_review=proposed.warrants_human_review,
    )


def accept_factor_comments(
    comments: list[FactorComment], factors: list[RiskFactor], rejected: list[str]
) -> list[FactorComment]:
    """Keep one comment per factor Python applied; record why others are dropped."""
    known_ids = []
    for factor in factors:
        known_ids.append(factor.factor_id)
    accepted: list[FactorComment] = []
    commented_ids: list[str] = []
    for comment in comments:
        problem = note_problem(
            comment.factor_id, "risk factor", known_ids, commented_ids
        )
        if problem is not None:
            rejected.append(f"factor comment {comment.factor_id}: {problem}")
            continue
        accepted.append(comment)
        commented_ids.append(comment.factor_id)
    return accepted
