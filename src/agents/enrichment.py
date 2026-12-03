"""The Enrichment agent (PRD F.2): the Python lookups, then one LLM interpretation.

The LLM's answer is only a proposal. Every evidence pointer in a finding is
checked by the evidence validator, and every note must name a conflict or data gap
that Python found; what fails is recorded in rejected_llm_items with the reason.
"""

import json

from pydantic import JsonValue

from src.agents.privacy import ask_privately
from src.agents.prompts import ENRICHMENT_SYSTEM_PROMPT
from src.config import Effort
from src.evidence.source_store import SourceStore
from src.evidence.validator import check_refs, evidence_status
from src.llm.client import LLMClient
from src.rules.enrichment_rules import run_enrichment_rules
from src.rules.policy import UnderwritingPolicy
from src.schemas.application import NormalizedApplication
from src.schemas.common import AgentName
from src.schemas.enrichment import (
    Conflict,
    ConflictNote,
    DataGap,
    EnrichmentInterpretation,
    EnrichmentResult,
    Finding,
    GapNote,
    ProposedFinding,
)
from src.schemas.intake import IntakeResult


def enrichment_agent(
    raw_application: dict[str, JsonValue],
    intake: IntakeResult,
    sources: SourceStore,
    policy: UnderwritingPolicy,
    llm: LLMClient,
    deployment: str,
    effort: Effort,
) -> EnrichmentResult:
    """Look up the outside records, then have the LLM interpret what was found.

    Args:
        raw_application: the application as submitted; citations of the
            application are checked against it (PRD H.3).
        intake: the Intake agent's result.
        sources: the outside records to look up.
        policy: the underwriting policy.
        llm: the client to ask; the agent sees only the LLMClient interface.
        deployment: the Foundry deployment to call; the caller picks it, because
            the last retry uses the other model (ADR-0005).
        effort: how hard the model should think.

    Raises:
        ValueError: Intake found the application unprocessable. The graph never
            sends such a case here, so this means a bug in the caller.
        RetryableError: passed on from the LLM call, so the caller can retry.
        NonRetryableError: passed on from the LLM call, or "privacy" when a
            personal value could not be hidden from the model.
    """
    application = intake.application
    if application is None:
        raise ValueError("enrichment needs a processable application; intake had none")
    rules = run_enrichment_rules(application, sources, policy)
    # Personal values in the prompt, including those inside record IDs and the
    # system's own text, are swapped for labels before the call and back after
    # it, so the model never sees them (ADR-0006).
    documents: list[JsonValue] = [raw_application]
    for record_id in rules.source_snapshots:
        documents.append(rules.source_snapshots[record_id])
    interpretation = ask_privately(
        llm,
        AgentName.ENRICHMENT,
        deployment,
        effort,
        ENRICHMENT_SYSTEM_PROMPT,
        build_user_prompt(application, rules),
        EnrichmentInterpretation,
        documents,
    )
    return accept_interpretation(rules, raw_application, sources, interpretation)


def application_fields(application: NormalizedApplication) -> dict[str, JsonValue]:
    """Return the form answers the LLM needs, laid out the way the application is.

    The layout matches the application, so a field the LLM cites is a real path.
    """
    disclosures = None
    if application.disclosures is not None:
        disclosures = application.disclosures.model_dump(mode="json")
    return {
        "application_id": application.application_id,
        "submitted_at": application.submitted_at.isoformat(),
        "vehicle": application.vehicle.model_dump(mode="json"),
        "disclosures": disclosures,
    }


def found_lines(rules: EnrichmentResult) -> str:
    """List the record facts, conflicts and data gaps, one per line, with their IDs."""
    lines = ["Record facts worked out by the system:"]
    for fact in rules.record_facts:
        value = json.dumps(fact.value, ensure_ascii=False)
        lines.append(f"- {fact.fact_id} {fact.name} = {value}")
    lines.append("")
    lines.append("Conflicts found by the system:")
    for conflict in rules.conflicts:
        label = (
            f"{conflict.conflict_id} ({conflict.severity}, {conflict.conflict_type})"
        )
        lines.append(f"- {label}: {conflict.description}")
    if not rules.conflicts:
        lines.append("- none")
    lines.append("")
    lines.append("Data gaps found by the system:")
    for gap in rules.data_gaps:
        lines.append(
            f"- {gap.gap_id} ({gap.severity}, {gap.source_type}): {gap.reason}"
        )
    if not rules.data_gaps:
        lines.append("- none")
    return "\n".join(lines)


def build_user_prompt(
    application: NormalizedApplication, rules: EnrichmentResult
) -> str:
    """Build the user message: form answers, statement, records and what was found.

    The form answers and the statement come from the applicant, so both are
    wrapped in tags that the system prompt calls untrusted data.
    """
    # ensure_ascii=False keeps letters such as "é" as they are. The default writes
    # "\u00e9", which the privacy layer would not recognise as part of a name.
    fields = json.dumps(application_fields(application), indent=2, ensure_ascii=False)
    statement = ""
    if application.applicant_statement is not None:
        statement = application.applicant_statement
    records = json.dumps(rules.source_snapshots, indent=2, ensure_ascii=False)
    return (
        f"<application_fields>\n{fields}\n</application_fields>\n\n"
        f"<applicant_statement>\n{statement}\n</applicant_statement>\n\n"
        f"<source_records>\n{records}\n</source_records>\n\n"
        f"{found_lines(rules)}"
    )


def accept_interpretation(
    rules: EnrichmentResult,
    raw_application: dict[str, JsonValue],
    sources: SourceStore,
    interpretation: EnrichmentInterpretation,
) -> EnrichmentResult:
    """Add the checked LLM items to the Python result.

    The lookups, record copies, facts, conflicts and data gaps are passed on
    unchanged: the LLM can only add findings and notes.
    """
    rejected: list[str] = []
    findings: list[Finding] = []
    for proposed in interpretation.findings:
        finding_id = f"FN-{len(findings) + 1:02d}"
        findings.append(
            check_finding(
                proposed,
                finding_id,
                raw_application,
                rules.source_snapshots,
                sources,
                rejected,
            )
        )
    return EnrichmentResult(
        lookups=rules.lookups,
        source_snapshots=rules.source_snapshots,
        record_facts=rules.record_facts,
        conflicts=rules.conflicts,
        data_gaps=rules.data_gaps,
        findings=findings,
        conflict_notes=accept_conflict_notes(
            interpretation.conflict_notes, rules.conflicts, rejected
        ),
        gap_notes=accept_gap_notes(interpretation.gap_notes, rules.data_gaps, rejected),
        rejected_llm_items=rejected,
    )


def check_finding(
    proposed: ProposedFinding,
    finding_id: str,
    raw_application: dict[str, JsonValue],
    source_snapshots: dict[str, JsonValue],
    sources: SourceStore,
    rejected: list[str],
) -> Finding:
    """Check every pointer of one finding and give it its evidence status.

    A finding with a bad pointer is kept, as UNVERIFIED, so a human still sees
    it; each bad pointer is recorded as a rejected line.
    """
    problems = check_refs(proposed.evidence, raw_application, source_snapshots, sources)
    for problem in problems:
        rejected.append(f"{finding_id}: {problem}")
    return Finding(
        finding_id=finding_id,
        summary=proposed.summary,
        direction=proposed.direction,
        materiality=proposed.materiality,
        evidence=proposed.evidence,
        evidence_status=evidence_status(proposed.evidence, problems),
    )


def note_problem(
    note_id: str, kind: str, known_ids: list[str], noted_ids: list[str]
) -> str | None:
    """Say why a note cannot be kept, or None if it names a new, known item.

    Args:
        note_id: the ID the note names, for example "CF-01".
        kind: what the ID names, "conflict" or "data gap", for the message.
        known_ids: the IDs Python found.
        noted_ids: the IDs that already have an accepted note.
    """
    if note_id not in known_ids:
        return f"no such {kind}"
    if note_id in noted_ids:
        return f"a note for this {kind} was already accepted"
    return None


def accept_conflict_notes(
    notes: list[ConflictNote], conflicts: list[Conflict], rejected: list[str]
) -> list[ConflictNote]:
    """Keep one note per conflict that Python found; record why others are dropped."""
    known_ids = []
    for conflict in conflicts:
        known_ids.append(conflict.conflict_id)
    accepted: list[ConflictNote] = []
    noted_ids: list[str] = []
    for note in notes:
        problem = note_problem(note.conflict_id, "conflict", known_ids, noted_ids)
        if problem is not None:
            rejected.append(f"conflict note {note.conflict_id}: {problem}")
            continue
        accepted.append(note)
        noted_ids.append(note.conflict_id)
    return accepted


def accept_gap_notes(
    notes: list[GapNote], data_gaps: list[DataGap], rejected: list[str]
) -> list[GapNote]:
    """Keep one note per data gap that Python found; record why others are dropped."""
    known_ids = []
    for gap in data_gaps:
        known_ids.append(gap.gap_id)
    accepted: list[GapNote] = []
    noted_ids: list[str] = []
    for note in notes:
        problem = note_problem(note.gap_id, "data gap", known_ids, noted_ids)
        if problem is not None:
            rejected.append(f"data gap note {note.gap_id}: {problem}")
            continue
        accepted.append(note)
        noted_ids.append(note.gap_id)
    return accepted
