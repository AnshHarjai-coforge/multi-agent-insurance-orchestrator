import pytest

from src.agents.enrichment import build_user_prompt, enrichment_agent
from src.llm.errors import RetryableError
from src.llm.fake import FakeLLMClient
from src.llm.faults import FaultInjectingLLMClient
from src.llm.recording import RecordingLLMClient
from src.rules.enrichment_rules import run_enrichment_rules
from src.rules.intake_rules import run_intake_rules
from src.schemas.common import AgentName
from src.schemas.enrichment import FindingDirection
from src.schemas.evidence import EvidenceStatus
from src.schemas.scenario import FaultPlan
from tests.helpers import (
    load_agent_io,
    load_application_raw,
    make_normalized_application,
    make_policy,
    make_source_store,
)

DEPLOYMENT = "claude-sonnet-5"


def _fake_llm(answer_name):
    """Return a fake client whose enrichment answer is one fixture file."""
    answer = load_agent_io("enrichment", answer_name)
    return FakeLLMClient({AgentName.ENRICHMENT: answer})


def _run_with(application_id, llm, deployment=DEPLOYMENT):
    """Run the enrichment agent on an application after the Python half of Intake."""
    raw = load_application_raw(application_id)
    intake = run_intake_rules(raw, make_policy())
    return enrichment_agent(
        raw, intake, make_source_store(), make_policy(), llm, deployment, "low"
    )


def _run(application_id, answer_name):
    """Run the enrichment agent with one scripted answer."""
    return _run_with(application_id, _fake_llm(answer_name))


def _rules_result(application_id):
    """Return what the Python half of Enrichment finds for an application."""
    application = make_normalized_application(application_id)
    return run_enrichment_rules(application, make_source_store(), make_policy())


def _ids(items, field):
    """Return the value of one ID field from each item, in order."""
    ids = []
    for item in items:
        ids.append(getattr(item, field))
    return ids


# ---------- findings ----------


def test_enrichment_agent_finding_with_valid_refs_is_verified():
    result = _run("APP-1004", "app_1004_conflict_explained")

    status = result.findings[0].evidence_status

    assert status == EvidenceStatus.VERIFIED


def test_enrichment_agent_findings_are_numbered_in_order():
    result = _run("APP-1004", "app_1004_conflict_explained")

    finding_ids = _ids(result.findings, "finding_id")

    assert finding_ids == ["FN-01", "FN-02"]


def test_enrichment_agent_finding_keeps_its_direction():
    result = _run("APP-1004", "app_1004_conflict_explained")

    direction = result.findings[0].direction

    assert direction == FindingDirection.INCREASES_RISK


def test_enrichment_agent_finding_with_unknown_field_is_unverified():
    result = _run("APP-1004", "app_1004_unknown_field")

    status = result.findings[0].evidence_status

    assert status == EvidenceStatus.UNVERIFIED


def test_enrichment_agent_unknown_field_is_recorded_as_rejected():
    result = _run("APP-1004", "app_1004_unknown_field")

    rejected = result.rejected_llm_items

    assert rejected == ["FN-01: CLM-88213 /claims/7: unknown field"]


def test_enrichment_agent_unverified_finding_is_kept():
    result = _run("APP-1004", "app_1004_unknown_field")

    findings = result.findings

    assert len(findings) == 1


def test_enrichment_agent_finding_citing_another_applicants_record_is_unverified():
    result = _run("APP-1004", "app_1004_other_applicant_record")

    status = result.findings[0].evidence_status

    assert status == EvidenceStatus.UNVERIFIED


def test_enrichment_agent_another_applicants_record_is_recorded_as_rejected():
    result = _run("APP-1004", "app_1004_other_applicant_record")

    rejected = result.rejected_llm_items

    assert rejected == ["FN-01: CLM-20417 /claims: record of another applicant"]


def test_enrichment_agent_finding_without_evidence_has_no_evidence_available():
    result = _run("APP-1004", "app_1004_no_evidence")

    status = result.findings[0].evidence_status

    assert status == EvidenceStatus.NO_EVIDENCE_AVAILABLE


# ---------- conflict notes ----------


def test_enrichment_agent_note_for_a_found_conflict_is_kept():
    result = _run("APP-1004", "app_1004_conflict_explained")

    note_ids = _ids(result.conflict_notes, "conflict_id")

    assert note_ids == ["CF-01"]


def test_enrichment_agent_note_for_unknown_conflict_is_dropped():
    result = _run("APP-1004", "app_1004_unknown_conflict")

    notes = result.conflict_notes

    assert notes == []


def test_enrichment_agent_note_for_unknown_conflict_is_recorded_as_rejected():
    result = _run("APP-1004", "app_1004_unknown_conflict")

    rejected = result.rejected_llm_items

    assert rejected == ["conflict note CF-09: no such conflict"]


def test_enrichment_agent_repeated_conflict_note_keeps_the_first():
    result = _run("APP-1004", "app_1004_repeated_conflict_note")

    notes = result.conflict_notes

    assert len(notes) == 1


def test_enrichment_agent_repeated_conflict_note_is_recorded_as_rejected():
    result = _run("APP-1004", "app_1004_repeated_conflict_note")

    rejected = result.rejected_llm_items

    assert rejected == [
        "conflict note CF-01: a note for this conflict was already accepted"
    ]


def test_enrichment_agent_llm_cannot_resolve_a_conflict():
    result = _run("APP-1004", "app_1004_conflict_called_resolved")

    conflicts = result.conflicts

    assert conflicts == _rules_result("APP-1004").conflicts


# ---------- data gap notes ----------


def test_enrichment_agent_notes_for_found_gaps_are_kept():
    result = _run("APP-1005", "app_1005_gaps_explained")

    note_ids = _ids(result.gap_notes, "gap_id")

    assert note_ids == ["DG-01", "DG-02"]


def test_enrichment_agent_note_for_unknown_gap_is_recorded_as_rejected():
    result = _run("APP-1005", "app_1005_unknown_gap")

    rejected = result.rejected_llm_items

    assert rejected == ["data gap note DG-07: no such data gap"]


def test_enrichment_agent_repeated_gap_note_keeps_the_first():
    result = _run("APP-1005", "app_1005_repeated_gap_note")

    notes = result.gap_notes

    assert len(notes) == 1


# ---------- the rule results are kept ----------


def test_enrichment_agent_keeps_the_rule_record_facts():
    result = _run("APP-1004", "app_1004_conflict_explained")

    record_facts = result.record_facts

    assert record_facts == _rules_result("APP-1004").record_facts


def test_enrichment_agent_keeps_the_rule_data_gaps():
    result = _run("APP-1005", "app_1005_gaps_explained")

    data_gaps = result.data_gaps

    assert data_gaps == _rules_result("APP-1005").data_gaps


def test_enrichment_agent_keeps_the_record_snapshots():
    result = _run("APP-1004", "app_1004_conflict_explained")

    snapshots = result.source_snapshots

    assert snapshots == _rules_result("APP-1004").source_snapshots


def test_enrichment_agent_accepted_answer_has_no_rejections():
    result = _run("APP-1004", "app_1004_conflict_explained")

    rejected = result.rejected_llm_items

    assert rejected == []


# ---------- inputs and the LLM call ----------


def test_enrichment_agent_unprocessable_intake_raises_value_error():
    raw = load_application_raw("APP-1009")
    intake = run_intake_rules(raw, make_policy())
    llm = _fake_llm("app_1004_no_evidence")

    with pytest.raises(ValueError):
        enrichment_agent(
            raw, intake, make_source_store(), make_policy(), llm, DEPLOYMENT, "low"
        )


def test_enrichment_agent_calls_the_given_deployment():
    llm = RecordingLLMClient(_fake_llm("app_1004_no_evidence"))

    _run_with("APP-1004", llm, deployment="claude-opus-5")

    assert llm.calls[0].deployment == "claude-opus-5"


def test_enrichment_agent_passes_on_llm_errors():
    plan = FaultPlan(agent=AgentName.ENRICHMENT, timeouts=1)
    llm = FaultInjectingLLMClient(_fake_llm("app_1004_no_evidence"), plan)

    with pytest.raises(RetryableError):
        _run_with("APP-1004", llm)


# ---------- the user prompt ----------


def _prompt(application_id):
    """Build the enrichment user prompt for an application."""
    application = make_normalized_application(application_id)
    return build_user_prompt(application, _rules_result(application_id))


def test_enrichment_prompt_shows_each_record_by_its_id():
    prompt = _prompt("APP-1004")

    assert '"CLM-88213": {' in prompt


def test_enrichment_prompt_shows_the_record_facts():
    prompt = _prompt("APP-1004")

    assert "- R-007 at_fault_accidents = 1" in prompt


def test_enrichment_prompt_shows_the_conflicts():
    prompt = _prompt("APP-1004")

    assert "- CF-01 (HIGH, UNDISCLOSED_ACCIDENT):" in prompt


def test_enrichment_prompt_shows_the_data_gaps():
    prompt = _prompt("APP-1005")

    assert "- DG-01 (HIGH, mvr):" in prompt


def test_enrichment_prompt_wraps_the_statement_in_tags():
    prompt = _prompt("APP-1004")

    assert (
        "<applicant_statement>\n"
        "Mostly drive to work. Had a minor scrape in a parking lot last year "
        "but it was nothing.\n"
        "</applicant_statement>"
    ) in prompt


@pytest.mark.parametrize("identifier", ["REYES, JORDAN", "Jordan", "1991-06-03"])
def test_enrichment_prompt_leaves_out_personal_identifiers(identifier):
    prompt = _prompt("APP-1004")

    assert identifier not in prompt
