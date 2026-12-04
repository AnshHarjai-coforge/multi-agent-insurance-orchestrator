"""What the app's Evidence and Full Trace tabs show (PRD H.4).

Each agent's claims with their evidence pointers, the value each pointer finds,
and the cited record as indented JSON lines with the cited ones marked.
Everything is read from a case's final state, which holds the application and a
copy of every record as it was at decision time.
"""

import json

from pydantic import JsonValue

from src.evidence.validator import read_pointer
from src.schemas.common import AgentName, Fact, Issue
from src.schemas.enrichment import Conflict, DataGap, EnrichmentResult, Finding
from src.schemas.evidence import EvidenceRef
from src.schemas.evidence_view import ClaimItem, RecordLine
from src.schemas.intake import IntakeResult, InterpretedFactName, StatementIssueType
from src.schemas.recommendation import Recommendation
from src.schemas.risk import Consideration, EligibilityHit, RiskAssessment, RiskFactor
from src.service.progress import counted


def as_object(value: JsonValue) -> dict[str, JsonValue]:
    """Return a JSON value that must be an object, typed as one.

    Raises:
        ValueError: the value is not an object.
    """
    if not isinstance(value, dict):
        raise ValueError("expected a JSON object")
    return value


# ---------- claim items: which agent made what ----------


def rule_items(agent: AgentName, slot: dict[str, JsonValue]) -> list[ClaimItem]:
    """Return the claims Python made in an agent's step, in the order it made them.

    Recommendation has none: its gates name no fields. An empty slot (the agent
    failed or was skipped) has none either.
    """
    if slot == {}:
        return []
    if agent == AgentName.INTAKE:
        return intake_rule_items(IntakeResult.model_validate(slot))
    if agent == AgentName.ENRICHMENT:
        return enrichment_rule_items(EnrichmentResult.model_validate(slot))
    if agent == AgentName.RISK_SCORING:
        return risk_rule_items(RiskAssessment.model_validate(slot))
    return []


def model_items(agent: AgentName, slot: dict[str, JsonValue]) -> list[ClaimItem]:
    """Return the claims the model made in an agent's step that Python accepted.

    Recommendation gives one item holding all its citations. Rejected claims
    are not items; rejected_items lists them.
    """
    items: list[ClaimItem] = []
    if slot == {}:
        return items
    if agent == AgentName.INTAKE:
        intake = IntakeResult.model_validate(slot)
        for fact in intake.facts:
            if is_statement_fact(fact):
                items.append(fact_item(fact))
        for issue in intake.issues:
            if is_statement_issue(issue):
                items.append(issue_item(issue))
    if agent == AgentName.ENRICHMENT:
        for finding in EnrichmentResult.model_validate(slot).findings:
            items.append(finding_item(finding))
    if agent == AgentName.RISK_SCORING:
        for consideration in RiskAssessment.model_validate(slot).considerations:
            items.append(consideration_item(consideration))
    if agent == AgentName.RECOMMENDATION:
        items.append(citations_item(Recommendation.model_validate(slot)))
    return items


def intake_rule_items(intake: IntakeResult) -> list[ClaimItem]:
    """Return the facts Python read from the form and the issues it found."""
    items = []
    for fact in intake.facts:
        if not is_statement_fact(fact):
            items.append(fact_item(fact))
    for issue in intake.issues:
        if not is_statement_issue(issue):
            items.append(issue_item(issue))
    return items


def enrichment_rule_items(enrichment: EnrichmentResult) -> list[ClaimItem]:
    """Return the record facts, conflicts and data gaps Python found."""
    items = []
    for fact in enrichment.record_facts:
        items.append(fact_item(fact))
    for conflict in enrichment.conflicts:
        items.append(conflict_item(conflict))
    for gap in enrichment.data_gaps:
        items.append(gap_item(gap))
    return items


def risk_rule_items(risk: RiskAssessment) -> list[ClaimItem]:
    """Return the scored factors and the knockout and refer rules that matched."""
    items = []
    for factor in risk.factors:
        items.append(factor_item(factor))
    for hit in risk.knockouts:
        items.append(hit_item(hit, "knockout"))
    for hit in risk.referrals:
        items.append(hit_item(hit, "refer rule"))
    return items


def is_statement_fact(fact: Fact) -> bool:
    """Tell whether the Intake model read this fact from the statement."""
    for name in InterpretedFactName:
        if fact.name == name:
            return True
    return False


def is_statement_issue(issue: Issue) -> bool:
    """Tell whether the Intake model found this issue in the statement."""
    for issue_type in StatementIssueType:
        if issue.issue_type == issue_type:
            return True
    return False


# ---------- claim items: one per kind of claim ----------


def fact_item(fact: Fact) -> ClaimItem:
    """Return a fact as a claim item: its name and value."""
    value = json.dumps(fact.value, ensure_ascii=False)
    return ClaimItem(
        item_id=fact.fact_id,
        tag="fact",
        text=f"{fact.name} = {value}",
        evidence_status=fact.evidence_status,
        evidence=fact.evidence,
    )


def issue_item(issue: Issue) -> ClaimItem:
    """Return an issue as a claim item. Issues carry no evidence status."""
    return ClaimItem(
        item_id=issue.issue_id,
        tag=f"{issue.issue_type} · {issue.severity}",
        text=issue.message,
        evidence_status=None,
        evidence=issue.evidence,
    )


def conflict_item(conflict: Conflict) -> ClaimItem:
    """Return a conflict as a claim item, citing both sides."""
    return ClaimItem(
        item_id=conflict.conflict_id,
        tag=f"{conflict.conflict_type} · {conflict.severity}",
        text=conflict.description,
        evidence_status=None,
        evidence=conflict.evidence,
    )


def gap_item(gap: DataGap) -> ClaimItem:
    """Return a data gap as a claim item. A missing record has nothing to cite."""
    return ClaimItem(
        item_id=gap.gap_id,
        tag=f"DATA_GAP · {gap.severity}",
        text=gap.reason,
        evidence_status=None,
        evidence=[],
    )


def factor_item(factor: RiskFactor) -> ClaimItem:
    """Return a risk factor as a claim item, tagged with its rule and points."""
    return ClaimItem(
        item_id=factor.factor_id,
        tag=f"{factor.rule_id} · {factor.points:+d}",
        text=factor.label,
        evidence_status=None,
        evidence=factor.evidence,
    )


def hit_item(hit: EligibilityHit, kind: str) -> ClaimItem:
    """Return a matched knockout or refer rule as a claim item."""
    return ClaimItem(
        item_id=hit.rule_id,
        tag=kind,
        text=hit.label,
        evidence_status=None,
        evidence=hit.evidence,
    )


def finding_item(finding: Finding) -> ClaimItem:
    """Return a finding as a claim item, tagged with its direction and weight."""
    return ClaimItem(
        item_id=finding.finding_id,
        tag=f"{finding.direction} · {finding.materiality}",
        text=finding.summary,
        evidence_status=finding.evidence_status,
        evidence=finding.evidence,
    )


def consideration_item(consideration: Consideration) -> ClaimItem:
    """Return a consideration as a claim item, saying if it asks for a human look."""
    tag = "not flagged for review"
    if consideration.warrants_human_review:
        tag = "flagged for human review"
    return ClaimItem(
        item_id=consideration.consideration_id,
        tag=tag,
        text=consideration.summary,
        evidence_status=consideration.evidence_status,
        evidence=consideration.evidence,
    )


def citations_item(recommendation: Recommendation) -> ClaimItem:
    """Return the recommendation's citations as one claim item, with its rationale."""
    citations = counted(len(recommendation.cited_evidence), "citation")
    return ClaimItem(
        item_id="citations",
        tag=f"{recommendation.outcome} · {citations}",
        text=recommendation.rationale,
        evidence_status=recommendation.cited_evidence_status,
        evidence=recommendation.cited_evidence,
    )


# ---------- records and the values pointers find ----------


def find_record(
    final_state: dict[str, JsonValue], source_id: str
) -> dict[str, JsonValue] | None:
    """Return the application or record a pointer names, or None if not in the case.

    The application is found by its ID; every other record by its copy in the
    enrichment slot, which an escalated case may not have.
    """
    application = as_object(final_state["application_raw"])
    if "application_id" in application:
        if application["application_id"] == source_id:
            return application
    enrichment = as_object(final_state["enrichment"])
    if "source_snapshots" not in enrichment:
        return None
    snapshots = as_object(enrichment["source_snapshots"])
    if source_id not in snapshots:
        return None
    return as_object(snapshots[source_id])


def cited_value(final_state: dict[str, JsonValue], ref: EvidenceRef) -> str:
    """Return the value a pointer finds, as short text.

    An object or list shows its size rather than its content, which the record
    view shows in full.
    """
    record = find_record(final_state, ref.source_id)
    if record is None:
        return "record not in this case"
    try:
        value = read_pointer(record, ref.field_path)
    except KeyError:
        return "field not found"
    if isinstance(value, dict) and value:
        return "{" + counted(len(value), "field") + "}"
    if isinstance(value, list) and value:
        if len(value) == 1:
            return "[1 entry]"
        return f"[{len(value)} entries]"
    return json.dumps(value, ensure_ascii=False)


def record_lines(record: JsonValue, pointer: str | None) -> list[RecordLine]:
    """Return a record as indented JSON lines, marking the lines the pointer cites.

    A pointer to an object or list marks all of its lines. None marks nothing,
    for showing a whole record.
    """
    lines = []
    for pair in json_lines(record, "", 0, None, True):
        cited = False
        if pointer is not None:
            # The "/" stops "/claim" from also marking "/claims".
            cited = pair[1] == pointer or pair[1].startswith(pointer + "/")
        lines.append(RecordLine(text=pair[0], cited=cited))
    return lines


def json_lines(
    value: JsonValue, pointer: str, indent: int, key: str | None, last: bool
) -> list[list[str]]:
    """Return a value as indented JSON lines, each paired with its field's pointer.

    Args:
        value: the value to write out.
        pointer: the JSON Pointer of the value inside the record.
        indent: how deep the value sits, two spaces per level.
        key: the value's field name, or None inside a list or at the top.
        last: True when no comma follows the value.
    """
    pad = "  " * indent
    head = pad
    if key is not None:
        head = pad + json.dumps(key, ensure_ascii=False) + ": "
    comma = ","
    if last:
        comma = ""
    if isinstance(value, dict) and value:
        lines = [[head + "{", pointer]]
        names = list(value)
        for index in range(len(names)):
            name = names[index]
            child = pointer + "/" + pointer_part(name)
            is_last = index == len(names) - 1
            lines = lines + json_lines(value[name], child, indent + 1, name, is_last)
        lines.append([pad + "}" + comma, pointer])
        return lines
    if isinstance(value, list) and value:
        lines = [[head + "[", pointer]]
        for index in range(len(value)):
            child = pointer + "/" + str(index)
            is_last = index == len(value) - 1
            lines = lines + json_lines(value[index], child, indent + 1, None, is_last)
        lines.append([pad + "]" + comma, pointer])
        return lines
    return [[head + json.dumps(value, ensure_ascii=False) + comma, pointer]]


def pointer_part(name: str) -> str:
    """Return a field name as written inside a JSON Pointer (RFC 6901)."""
    # "~" must be written first, or the "~" of a written "/" would be doubled.
    return name.replace("~", "~0").replace("/", "~1")


# ---------- the Evidence tab: key factors and rejected claims ----------


def key_factor_chain(
    final_state: dict[str, JsonValue], item_id: str
) -> list[ClaimItem]:
    """Return a key factor and, for a risk factor, the facts it was scored from.

    This is the chain from the recommendation down to the source fields
    (PRD H.2): a finding or consideration cites its fields itself.

    Raises:
        KeyError: no claim in the case has this ID.
    """
    risk = as_object(final_state[AgentName.RISK_SCORING])
    if risk != {}:
        for factor in RiskAssessment.model_validate(risk).factors:
            if factor.factor_id == item_id:
                chain = [factor_item(factor)]
                for fact_id in factor.input_fact_ids:
                    chain.append(find_item(final_state, fact_id))
                return chain
    return [find_item(final_state, item_id)]


def find_item(final_state: dict[str, JsonValue], item_id: str) -> ClaimItem:
    """Return the claim with this ID, whichever agent made it.

    Raises:
        KeyError: no claim in the case has this ID.
    """
    for agent in AgentName:
        slot = as_object(final_state[agent])
        for claim in rule_items(agent, slot) + model_items(agent, slot):
            if claim.item_id == item_id:
                return claim
    raise KeyError(item_id)


def rejected_items(final_state: dict[str, JsonValue]) -> list[str]:
    """Return every model item an agent rejected, each line naming the agent.

    Agents that failed or were skipped have an empty slot and add nothing.
    """
    lines = []
    for agent in AgentName:
        slot = as_object(final_state[agent])
        if "rejected_llm_items" not in slot:
            continue
        rejected = slot["rejected_llm_items"]
        if not isinstance(rejected, list):
            raise ValueError(f"{agent} rejected_llm_items is not a list")
        for line in rejected:
            lines.append(f"{agent}: {line}")
    return lines
