import pytest

from src.schemas.common import AgentName, Fact, IssueType
from src.schemas.enrichment import Finding, FindingDirection, Materiality
from src.schemas.evidence import EvidenceRef, EvidenceStatus
from src.schemas.risk import Consideration
from src.service.evidence_view import (
    cited_value,
    find_record,
    key_factor_chain,
    model_items,
    record_lines,
    rejected_items,
    rule_items,
)
from tests.helpers import (
    make_enrichment_result,
    make_evidence_ref,
    make_intake_result,
    make_recommendation,
    make_risk_assessment,
)

APPLICATION = {
    "application_id": "APP-9001",
    "disclosures": {"accidents_5y": 0},
    "applicant_statement": "Had a minor scrape last year.",
}
CLAIMS_RECORD = {
    "record_id": "CLM-88213",
    "claims": [{"fault": "AF", "amount_paid": 6840}],
}


def _ids(items):
    """Return the item IDs of a list of claim items, in order."""
    ids = []
    for item in items:
        ids.append(item.item_id)
    return ids


def _dump(model):
    """Return a result model as the plain data a state slot holds."""
    return model.model_dump(mode="json")


def _finding():
    """Return a verified finding that cites the claim's fault field."""
    return Finding(
        finding_id="FN-01",
        summary="An undisclosed at-fault claim.",
        direction=FindingDirection.INCREASES_RISK,
        materiality=Materiality.HIGH,
        evidence=[make_evidence_ref()],
        evidence_status=EvidenceStatus.VERIFIED,
    )


def _final_state():
    """Return a decided case's final state built from the helper results."""
    enrichment = make_enrichment_result()
    enrichment.source_snapshots = {"CLM-88213": CLAIMS_RECORD}
    enrichment.findings = [_finding()]
    return {
        "application_raw": APPLICATION,
        "intake": _dump(make_intake_result()),
        "enrichment": _dump(enrichment),
        "risk_scoring": _dump(make_risk_assessment()),
        "recommendation": _dump(make_recommendation()),
        "escalation": {},
        "system_decision": {},
    }


def _cited_texts(lines):
    """Return the text of the lines marked as cited."""
    texts = []
    for line in lines:
        if line.cited:
            texts.append(line.text)
    return texts


# ---------- rule_items and model_items ----------


def test_rule_items_intake_gives_form_facts_then_issues():
    items = rule_items(AgentName.INTAKE, _dump(make_intake_result()))

    assert _ids(items) == ["F-001", "I-001"]


def test_rule_items_fact_text_is_its_name_and_value():
    items = rule_items(AgentName.INTAKE, _dump(make_intake_result()))

    assert items[0].text == "annual_mileage = 12000"


def test_model_items_intake_gives_statement_facts_and_issues():
    intake = make_intake_result()
    statement = EvidenceRef(
        source_id="APP-9001", field_path="/applicant_statement", quote="a scrape"
    )
    intake.facts.append(
        Fact(
            fact_id="F-002",
            name="undisclosed_incident_mentioned",
            value=True,
            evidence=[statement],
            evidence_status=EvidenceStatus.VERIFIED,
        )
    )
    intake.issues.append(intake.issues[0].model_copy())
    intake.issues[1].issue_id = "I-002"
    intake.issues[1].issue_type = IssueType.INCONSISTENT

    items = model_items(AgentName.INTAKE, _dump(intake))

    assert _ids(items) == ["F-002", "I-002"]


def test_rule_items_enrichment_gives_record_facts_then_conflicts():
    items = rule_items(AgentName.ENRICHMENT, _dump(make_enrichment_result()))

    assert _ids(items) == ["R-003", "CF-01"]


def test_rule_items_conflict_has_no_evidence_status():
    items = rule_items(AgentName.ENRICHMENT, _dump(make_enrichment_result()))

    assert items[1].evidence_status is None


def test_model_items_enrichment_gives_the_findings():
    enrichment = make_enrichment_result()
    enrichment.findings = [_finding()]

    items = model_items(AgentName.ENRICHMENT, _dump(enrichment))

    assert _ids(items) == ["FN-01"]


def test_rule_items_risk_scoring_tags_each_factor_with_its_rule_and_points():
    items = rule_items(AgentName.RISK_SCORING, _dump(make_risk_assessment()))

    assert items[0].tag == "R-ACCIDENT-AT-FAULT · +12"


def test_model_items_risk_scoring_gives_the_considerations():
    risk = make_risk_assessment()
    risk.considerations = [
        Consideration(
            consideration_id="CN-01",
            summary="The accident ages out in two years.",
            evidence=[make_evidence_ref()],
            evidence_status=EvidenceStatus.VERIFIED,
            warrants_human_review=False,
        )
    ]

    items = model_items(AgentName.RISK_SCORING, _dump(risk))

    assert _ids(items) == ["CN-01"]


def test_model_items_recommendation_gives_one_item_with_every_citation():
    items = model_items(AgentName.RECOMMENDATION, _dump(make_recommendation()))

    assert items[0].evidence == [make_evidence_ref()]


def test_rule_items_recommendation_has_no_items():
    items = rule_items(AgentName.RECOMMENDATION, _dump(make_recommendation()))

    assert items == []


def test_model_items_empty_slot_has_no_items():
    items = model_items(AgentName.RISK_SCORING, {})

    assert items == []


# ---------- find_record and cited_value ----------


def test_find_record_application_id_gives_the_application():
    record = find_record(_final_state(), "APP-9001")

    assert record == APPLICATION


def test_find_record_record_id_gives_its_snapshot():
    record = find_record(_final_state(), "CLM-88213")

    assert record == CLAIMS_RECORD


def test_find_record_unknown_id_gives_none():
    record = find_record(_final_state(), "MVR-XX-0")

    assert record is None


def test_find_record_escalated_case_without_enrichment_gives_none():
    final_state = _final_state()
    final_state["enrichment"] = {}

    record = find_record(final_state, "CLM-88213")

    assert record is None


def test_cited_value_field_gives_its_value_as_json():
    value = cited_value(_final_state(), make_evidence_ref())

    assert value == '"AF"'


def test_cited_value_object_gives_its_field_count():
    ref = EvidenceRef(source_id="CLM-88213", field_path="/claims/0")

    value = cited_value(_final_state(), ref)

    assert value == "{2 fields}"


def test_cited_value_list_gives_its_entry_count():
    ref = EvidenceRef(source_id="CLM-88213", field_path="/claims")

    value = cited_value(_final_state(), ref)

    assert value == "[1 entry]"


def test_cited_value_missing_field_says_so():
    ref = EvidenceRef(source_id="CLM-88213", field_path="/claims/0/vin")

    value = cited_value(_final_state(), ref)

    assert value == "field not found"


def test_cited_value_record_outside_the_case_says_so():
    ref = EvidenceRef(source_id="MVR-XX-0", field_path="/license_status")

    value = cited_value(_final_state(), ref)

    assert value == "record not in this case"


# ---------- record_lines ----------


def test_record_lines_marks_the_cited_field():
    lines = record_lines(CLAIMS_RECORD, "/claims/0/fault")

    assert _cited_texts(lines) == ['      "fault": "AF",']


def test_record_lines_cited_object_marks_all_its_lines():
    lines = record_lines(CLAIMS_RECORD, "/claims/0")

    assert len(_cited_texts(lines)) == 4


def test_record_lines_does_not_mark_a_field_that_only_starts_the_same():
    record = {"claim": 1, "claims": 2}

    lines = record_lines(record, "/claim")

    assert _cited_texts(lines) == ['  "claim": 1,']


def test_record_lines_without_a_pointer_marks_nothing():
    lines = record_lines(CLAIMS_RECORD, None)

    assert _cited_texts(lines) == []


def test_record_lines_gives_indented_json():
    lines = record_lines({"a": [1]}, None)

    texts = []
    for line in lines:
        texts.append(line.text)
    assert texts == ["{", '  "a": [', "    1", "  ]", "}"]


# ---------- key_factor_chain ----------


def test_key_factor_chain_risk_factor_is_followed_by_its_input_facts():
    chain = key_factor_chain(_final_state(), "RF-01")

    assert _ids(chain) == ["RF-01", "R-003"]


def test_key_factor_chain_finding_is_the_finding_alone():
    chain = key_factor_chain(_final_state(), "FN-01")

    assert _ids(chain) == ["FN-01"]


def test_key_factor_chain_unknown_id_raises_key_error():
    with pytest.raises(KeyError):
        key_factor_chain(_final_state(), "FN-99")


# ---------- rejected_items ----------


def test_rejected_items_names_the_agent_on_each_line():
    final_state = _final_state()
    final_state["enrichment"]["rejected_llm_items"] = ["finding 3: field not found"]

    lines = rejected_items(final_state)

    assert lines == ["enrichment: finding 3: field not found"]


def test_rejected_items_escalated_case_skips_empty_slots():
    final_state = _final_state()
    final_state["risk_scoring"] = {}
    final_state["recommendation"] = {}

    lines = rejected_items(final_state)

    assert lines == []
