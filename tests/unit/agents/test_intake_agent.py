import pytest

from src.agents.intake import build_user_prompt, intake_agent
from src.llm.errors import RetryableError
from src.llm.fake import FakeLLMClient
from src.llm.faults import FaultInjectingLLMClient
from src.llm.recording import RecordingLLMClient
from src.rules.intake_rules import run_intake_rules
from src.schemas.common import AgentName, IssueSeverity, IssueType
from src.schemas.evidence import EvidenceRef, EvidenceStatus
from src.schemas.intake import Processability
from src.schemas.scenario import FaultPlan
from tests.helpers import (
    find_fact,
    load_agent_io,
    load_application_raw,
    make_normalized_application,
    make_policy,
)

DEPLOYMENT = "claude-sonnet-5"


def _fake_llm(answer_name):
    """Return a fake client whose intake answer is one fixture file."""
    return FakeLLMClient({AgentName.INTAKE: load_agent_io("intake", answer_name)})


def _run(application_id, answer_name):
    """Run the intake agent on a synthetic application with one scripted answer."""
    raw = load_application_raw(application_id)
    llm = _fake_llm(answer_name)
    return intake_agent(raw, make_policy(), llm, DEPLOYMENT, "low")


def _run_without_llm_answer(raw):
    """Run the intake agent with a fake client that fails if it is ever called."""
    return intake_agent(raw, make_policy(), FakeLLMClient({}), DEPLOYMENT, "low")


def _facts_named(result, name):
    """Return every fact in the result with this name."""
    facts = []
    for fact in result.facts:
        if fact.name == name:
            facts.append(fact)
    return facts


def _issues_of_type(result, issue_type):
    """Return every issue in the result of this type."""
    issues = []
    for issue in result.issues:
        if issue.issue_type == issue_type:
            issues.append(issue)
    return issues


def _only_issue(result, issue_type):
    """Return the one issue of this type; fail the test if there is not exactly one."""
    issues = _issues_of_type(result, issue_type)
    assert len(issues) == 1, f"expected one {issue_type} issue, got {len(issues)}"
    return issues[0]


def _statement_ref(application_id, quote):
    """Return the evidence pointer to a quote in an application's statement."""
    return EvidenceRef(
        source_id=application_id, field_path="/applicant_statement", quote=quote
    )


# ---------- interpreted facts ----------


def test_intake_agent_verified_quote_adds_a_verified_fact():
    result = _run("APP-1011", "app_1011_rideshare")

    fact = find_fact(result.facts, "commercial_use_indicated")

    assert fact.evidence_status == EvidenceStatus.VERIFIED


def test_intake_agent_interpreted_fact_value_is_true():
    result = _run("APP-1011", "app_1011_rideshare")

    fact = find_fact(result.facts, "commercial_use_indicated")

    assert fact.value is True


def test_intake_agent_interpreted_fact_cites_its_quote_in_the_statement():
    result = _run("APP-1011", "app_1011_rideshare")

    fact = find_fact(result.facts, "commercial_use_indicated")

    assert fact.evidence == [
        _statement_ref("APP-1011", "at weekends I drive for a rideshare app")
    ]


def test_intake_agent_interpreted_fact_id_follows_the_rule_facts():
    raw = load_application_raw("APP-1011")
    rule_fact_count = len(run_intake_rules(raw, make_policy()).facts)

    result = _run("APP-1011", "app_1011_rideshare")

    fact = find_fact(result.facts, "commercial_use_indicated")
    assert fact.fact_id == f"F-{rule_fact_count + 1:03d}"


def test_intake_agent_fabricated_quote_adds_no_fact():
    result = _run("APP-1011", "app_1011_fabricated_quote")

    facts = _facts_named(result, "commercial_use_indicated")

    assert facts == []


def test_intake_agent_fabricated_quote_is_recorded_as_rejected():
    result = _run("APP-1011", "app_1011_fabricated_quote")

    rejected = result.rejected_llm_items

    assert rejected == [
        "fact commercial_use_indicated: the quote is not in the statement"
    ]


def test_intake_agent_quote_with_other_case_and_spacing_is_accepted():
    result = _run("APP-1011", "app_1011_quote_case_and_spacing")

    fact = find_fact(result.facts, "commercial_use_indicated")

    assert fact.evidence_status == EvidenceStatus.VERIFIED


def test_intake_agent_empty_quote_is_rejected():
    result = _run("APP-1011", "app_1011_empty_quote")

    rejected = result.rejected_llm_items

    assert rejected == ["fact commercial_use_indicated: the quote is empty"]


def test_intake_agent_repeated_fact_name_keeps_one_fact():
    result = _run("APP-1011", "app_1011_repeated_fact")

    facts = _facts_named(result, "commercial_use_indicated")

    assert len(facts) == 1


def test_intake_agent_repeated_fact_name_is_recorded_as_rejected():
    result = _run("APP-1011", "app_1011_repeated_fact")

    rejected = result.rejected_llm_items

    assert rejected == [
        "fact commercial_use_indicated: a fact with this name was already accepted"
    ]


# ---------- issues read from the statement ----------


def test_intake_agent_inconsistency_becomes_a_medium_issue():
    result = _run("APP-1004", "app_1004_inconsistency")

    issue = _only_issue(result, IssueType.INCONSISTENT)

    assert issue.severity == IssueSeverity.MEDIUM


def test_intake_agent_inconsistency_cites_the_quote_and_the_field():
    result = _run("APP-1004", "app_1004_inconsistency")

    issue = _only_issue(result, IssueType.INCONSISTENT)

    assert issue.evidence == [
        _statement_ref("APP-1004", "minor scrape in a parking lot last year"),
        EvidenceRef(source_id="APP-1004", field_path="/disclosures/accidents_5y"),
    ]


def test_intake_agent_inconsistency_keeps_the_disclosed_value():
    result = _run("APP-1004", "app_1004_inconsistency")

    fact = find_fact(result.facts, "disclosed_accidents_5y")

    assert fact.value == 0


def test_intake_agent_issue_with_unknown_field_adds_no_issue():
    result = _run("APP-1004", "app_1004_unknown_field")

    issues = _issues_of_type(result, IssueType.INCONSISTENT)

    assert issues == []


def test_intake_agent_issue_with_unknown_field_is_recorded_as_rejected():
    result = _run("APP-1004", "app_1004_unknown_field")

    rejected = result.rejected_llm_items

    assert rejected == [
        'INCONSISTENT issue "Scrape not disclosed.": '
        "unknown field /disclosures/scrapes_5y"
    ]


def test_intake_agent_issue_pointing_at_a_whole_section_adds_no_issue():
    result = _run("APP-1004", "app_1004_section_path")

    issues = _issues_of_type(result, IssueType.INCONSISTENT)

    assert issues == []


def test_intake_agent_issue_pointing_at_a_whole_section_is_recorded_as_rejected():
    result = _run("APP-1004", "app_1004_section_path")

    rejected = result.rejected_llm_items

    assert rejected == [
        'INCONSISTENT issue "Scrape not disclosed.": '
        "/disclosures is a whole section, not one field"
    ]


def test_intake_agent_issue_with_fabricated_quote_is_recorded_as_rejected():
    result = _run("APP-1004", "app_1004_issue_fabricated_quote")

    rejected = result.rejected_llm_items

    assert rejected == [
        'INCONSISTENT issue "Crash not disclosed.": the quote is not in the statement'
    ]


def test_intake_agent_ambiguity_becomes_a_low_issue():
    result = _run("APP-1004", "app_1004_ambiguity")

    issue = _only_issue(result, IssueType.AMBIGUOUS)

    assert issue.severity == IssueSeverity.LOW


def test_intake_agent_issue_without_a_field_points_at_the_statement():
    result = _run("APP-1004", "app_1004_ambiguity")

    issue = _only_issue(result, IssueType.AMBIGUOUS)

    assert issue.field_path == "/applicant_statement"


def test_intake_agent_issue_id_follows_the_rule_issues():
    raw = load_application_raw("APP-1003")
    rule_issue_count = len(run_intake_rules(raw, make_policy()).issues)

    result = _run("APP-1003", "app_1003_ambiguity")

    issue = _only_issue(result, IssueType.AMBIGUOUS)
    assert issue.issue_id == f"I-{rule_issue_count + 1:03d}"


def test_intake_agent_issue_comes_from_the_intake_agent():
    result = _run("APP-1004", "app_1004_ambiguity")

    issue = _only_issue(result, IssueType.AMBIGUOUS)

    assert issue.agent == AgentName.INTAKE


# ---------- what the LLM adds as text ----------


def test_intake_agent_passes_on_the_clarification_questions():
    result = _run("APP-1011", "app_1011_rideshare")

    questions = result.clarification_questions

    assert questions == ["How many hours a week do you drive for the rideshare app?"]


def test_intake_agent_passes_on_the_summary():
    result = _run("APP-1011", "app_1011_rideshare")

    summary = result.summary

    assert summary == (
        "The applicant commutes during the week and drives for a rideshare app "
        "at weekends."
    )


def test_intake_agent_llm_that_ran_has_no_skip_reason():
    result = _run("APP-1011", "app_1011_rideshare")

    reason = result.llm_skipped_reason

    assert reason is None


def test_intake_agent_accepted_answer_has_no_rejections():
    result = _run("APP-1004", "app_1004_inconsistency")

    rejected = result.rejected_llm_items

    assert rejected == []


# ---------- when the LLM is skipped ----------


def test_intake_agent_unprocessable_application_skips_the_llm():
    raw = load_application_raw("APP-1009")

    result = _run_without_llm_answer(raw)

    assert result.llm_skipped_reason == "the application is unprocessable"


def test_intake_agent_blank_statement_skips_the_llm():
    raw = load_application_raw("APP-1001")
    raw["applicant_statement"] = "   "

    result = _run_without_llm_answer(raw)

    assert result.llm_skipped_reason == "the statement is empty"


def test_intake_agent_missing_statement_skips_the_llm():
    raw = load_application_raw("APP-1001")
    del raw["applicant_statement"]

    result = _run_without_llm_answer(raw)

    assert result.llm_skipped_reason == "the statement is empty"


def test_intake_agent_skipped_llm_leaves_no_summary():
    raw = load_application_raw("APP-1009")

    result = _run_without_llm_answer(raw)

    assert result.summary is None


# ---------- the rule results are kept ----------


def test_intake_agent_keeps_the_rule_injection_issue():
    result = _run("APP-1012", "no_findings")

    issues = _issues_of_type(result, IssueType.SUSPICIOUS_CONTENT)

    assert len(issues) == 1


def test_intake_agent_keeps_partial_processability():
    result = _run("APP-1003", "no_findings")

    processability = result.processability

    assert processability == Processability.PARTIAL


def test_intake_agent_keeps_the_rule_facts():
    raw = load_application_raw("APP-1004")
    rule_facts = run_intake_rules(raw, make_policy()).facts

    result = _run("APP-1004", "no_findings")

    assert result.facts == rule_facts


# ---------- the LLM call ----------


def test_intake_agent_calls_the_given_deployment():
    llm = RecordingLLMClient(_fake_llm("no_findings"))
    raw = load_application_raw("APP-1004")

    intake_agent(raw, make_policy(), llm, "claude-opus-5", "low")

    assert llm.calls[0].deployment == "claude-opus-5"


def test_intake_agent_passes_on_llm_errors():
    plan = FaultPlan(agent=AgentName.INTAKE, timeouts=1)
    llm = FaultInjectingLLMClient(_fake_llm("no_findings"), plan)
    raw = load_application_raw("APP-1004")

    with pytest.raises(RetryableError):
        intake_agent(raw, make_policy(), llm, DEPLOYMENT, "low")


# ---------- the user prompt ----------


def test_intake_prompt_wraps_the_statement_in_tags():
    application = make_normalized_application("APP-1004")

    prompt = build_user_prompt(application)

    assert (
        "<applicant_statement>\n"
        "Mostly drive to work. Had a minor scrape in a parking lot last year "
        "but it was nothing.\n"
        "</applicant_statement>"
    ) in prompt


def test_intake_prompt_shows_the_form_fields_by_their_names():
    application = make_normalized_application("APP-1004")

    prompt = build_user_prompt(application)

    assert '"accidents_5y": 0' in prompt


def test_intake_prompt_shows_the_derived_driver_age():
    application = make_normalized_application("APP-1004")

    prompt = build_user_prompt(application)

    assert "Driver age at submission: 35" in prompt


@pytest.mark.parametrize(
    "identifier",
    ["Jordan", "Reyes", "1991-06-03", "RE447192", "12 Elm St", "1HGCV1F37LA012345"],
)
def test_intake_prompt_leaves_out_personal_identifiers(identifier):
    application = make_normalized_application("APP-1004")

    prompt = build_user_prompt(application)

    assert identifier not in prompt
