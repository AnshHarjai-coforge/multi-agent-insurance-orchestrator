import pytest

from src.agents.risk_scoring import build_user_prompt, risk_scoring_agent
from src.llm.errors import RetryableError
from src.llm.fake import FakeLLMClient
from src.llm.faults import FaultInjectingLLMClient
from src.llm.recording import RecordingLLMClient
from src.rules.enrichment_rules import run_enrichment_rules
from src.rules.intake_rules import run_intake_rules
from src.rules.scoring import score_facts
from src.schemas.common import AgentName
from src.schemas.evidence import EvidenceStatus
from src.schemas.scenario import FaultPlan
from tests.helpers import (
    load_agent_io,
    load_application_raw,
    make_policy,
    make_source_store,
)

DEPLOYMENT = "claude-sonnet-5"


def _fake_llm(answer_name):
    """Return a fake client whose risk scoring answer is one fixture file."""
    answer = load_agent_io("risk_scoring", answer_name)
    return FakeLLMClient({AgentName.RISK_SCORING: answer})


def _inputs(application_id):
    """Return the application, and what the Python halves of Intake and Enrichment
    find for it."""
    raw = load_application_raw(application_id)
    policy = make_policy()
    intake = run_intake_rules(raw, policy)
    enrichment = run_enrichment_rules(intake.application, make_source_store(), policy)
    return raw, intake, enrichment


def _run_with(application_id, llm, deployment=DEPLOYMENT):
    """Run the risk scoring agent on an application after the Python halves."""
    raw, intake, enrichment = _inputs(application_id)
    return risk_scoring_agent(
        raw,
        intake,
        enrichment,
        make_source_store(),
        make_policy(),
        llm,
        deployment,
        "medium",
    )


def _run(application_id, answer_name):
    """Run the risk scoring agent with one scripted answer."""
    return _run_with(application_id, _fake_llm(answer_name))


def _rules_score(application_id):
    """Return what the scoring rules alone give for an application."""
    _, intake, enrichment = _inputs(application_id)
    return score_facts(intake.facts + enrichment.record_facts, make_policy())


def _ids(items, field):
    """Return the value of one ID field from each item, in order."""
    ids = []
    for item in items:
        ids.append(getattr(item, field))
    return ids


# ---------- the score stays the rules' score ----------


def test_risk_scoring_agent_score_is_the_rule_score():
    result = _run("APP-1004", "app_1004_explained")

    score = result.score

    assert score == _rules_score("APP-1004").score


def test_risk_scoring_agent_answer_with_a_score_leaves_the_score_unchanged():
    result = _run("APP-1004", "app_1004_score_in_answer")

    score = result.score

    assert score == _rules_score("APP-1004").score


def test_risk_scoring_agent_answer_with_a_band_leaves_the_band_unchanged():
    result = _run("APP-1004", "app_1004_score_in_answer")

    band = result.band

    assert band == _rules_score("APP-1004").band


def test_risk_scoring_agent_keeps_the_rule_factors():
    result = _run("APP-1004", "app_1004_explained")

    factors = result.factors

    assert factors == _rules_score("APP-1004").factors


def test_risk_scoring_agent_keeps_the_rule_knockouts():
    result = _run("APP-1010", "explanation_only")

    knockouts = result.knockouts

    assert knockouts == _rules_score("APP-1010").knockouts


def test_risk_scoring_agent_keeps_the_rule_missing_inputs():
    result = _run("APP-1005", "explanation_only")

    missing = result.missing_inputs

    assert missing == _rules_score("APP-1005").missing_inputs


# ---------- explanation and factor comments ----------


def test_risk_scoring_agent_keeps_the_explanation():
    result = _run("APP-1004", "app_1004_explained")

    explanation = result.explanation

    assert (
        explanation
        == load_agent_io("risk_scoring", "app_1004_explained")["explanation"]
    )


def test_risk_scoring_agent_comments_on_applied_factors_are_kept():
    result = _run("APP-1004", "app_1004_explained")

    factor_ids = _ids(result.factor_commentary, "factor_id")

    assert factor_ids == ["RF-01", "RF-02", "RF-03", "RF-04"]


def test_risk_scoring_agent_comment_on_unknown_factor_is_dropped():
    result = _run("APP-1004", "app_1004_unknown_factor")

    commentary = result.factor_commentary

    assert commentary == []


def test_risk_scoring_agent_comment_on_unknown_factor_is_recorded_as_rejected():
    result = _run("APP-1004", "app_1004_unknown_factor")

    rejected = result.rejected_llm_items

    assert rejected == ["factor comment RF-09: no such risk factor"]


def test_risk_scoring_agent_repeated_factor_comment_keeps_the_first():
    result = _run("APP-1004", "app_1004_repeated_factor_comment")

    comment = result.factor_commentary[0].comment

    assert comment == "One at-fault collision 14 months ago."


def test_risk_scoring_agent_repeated_factor_comment_is_recorded_as_rejected():
    result = _run("APP-1004", "app_1004_repeated_factor_comment")

    rejected = result.rejected_llm_items

    assert rejected == [
        "factor comment RF-01: a note for this risk factor was already accepted"
    ]


# ---------- considerations ----------


def test_risk_scoring_agent_consideration_with_valid_refs_is_verified():
    result = _run("APP-1004", "app_1004_explained")

    status = result.considerations[0].evidence_status

    assert status == EvidenceStatus.VERIFIED


def test_risk_scoring_agent_consideration_with_a_verified_quote_is_verified():
    result = _run("APP-1004", "app_1004_explained")

    status = result.considerations[1].evidence_status

    assert status == EvidenceStatus.VERIFIED


def test_risk_scoring_agent_considerations_are_numbered_in_order():
    result = _run("APP-1004", "app_1004_explained")

    consideration_ids = _ids(result.considerations, "consideration_id")

    assert consideration_ids == ["CN-01", "CN-02"]


def test_risk_scoring_agent_consideration_keeps_its_human_review_flag():
    result = _run("APP-1004", "app_1004_explained")

    flag = result.considerations[0].warrants_human_review

    assert flag is True


def test_risk_scoring_agent_consideration_with_unknown_field_is_unverified():
    result = _run("APP-1004", "app_1004_consideration_unknown_field")

    status = result.considerations[0].evidence_status

    assert status == EvidenceStatus.UNVERIFIED


def test_risk_scoring_agent_consideration_unknown_field_is_recorded_as_rejected():
    result = _run("APP-1004", "app_1004_consideration_unknown_field")

    rejected = result.rejected_llm_items

    assert rejected == ["CN-01: CLM-88213 /claims/7: unknown field"]


def test_risk_scoring_agent_unverified_consideration_is_kept():
    result = _run("APP-1004", "app_1004_consideration_unknown_field")

    considerations = result.considerations

    assert len(considerations) == 1


def test_risk_scoring_agent_unverified_consideration_leaves_the_score_unchanged():
    result = _run("APP-1004", "app_1004_consideration_unknown_field")

    score = result.score

    assert score == _rules_score("APP-1004").score


def test_risk_scoring_agent_consideration_without_evidence_has_none_available():
    result = _run("APP-1004", "app_1004_consideration_no_evidence")

    status = result.considerations[0].evidence_status

    assert status == EvidenceStatus.NO_EVIDENCE_AVAILABLE


def test_risk_scoring_agent_accepted_answer_has_no_rejections():
    result = _run("APP-1004", "app_1004_explained")

    rejected = result.rejected_llm_items

    assert rejected == []


# ---------- the LLM call ----------


def test_risk_scoring_agent_calls_the_given_deployment():
    llm = RecordingLLMClient(_fake_llm("explanation_only"))

    _run_with("APP-1004", llm, deployment="claude-opus-5")

    assert llm.calls[0].deployment == "claude-opus-5"


def test_risk_scoring_agent_passes_on_llm_errors():
    plan = FaultPlan(agent=AgentName.RISK_SCORING, timeouts=1)
    llm = FaultInjectingLLMClient(_fake_llm("explanation_only"), plan)

    with pytest.raises(RetryableError):
        _run_with("APP-1004", llm)


# ---------- the user prompt ----------


def _prompt(application_id):
    """Build the risk scoring user prompt for an application."""
    _, intake, enrichment = _inputs(application_id)
    assessment = _rules_score(application_id)
    policy = make_policy()
    return build_user_prompt(
        intake, enrichment, assessment, policy.bands, policy.history
    )


def test_risk_scoring_prompt_shows_the_submission_date():
    # The lookback windows count back from this date, so the model needs it.
    prompt = _prompt("APP-1004")

    assert "submitted on 2026-11-02" in prompt


def test_risk_scoring_prompt_shows_the_minimum_paid_claim():
    # Claims at or below the minimum are left out of the score on purpose too.
    prompt = _prompt("APP-1004")

    assert "claims that paid $1,000 or less are not counted" in prompt


def test_risk_scoring_prompt_shows_the_lookback_windows():
    prompt = _prompt("APP-1004")

    assert "minor violations 36 months" in prompt


def test_risk_scoring_prompt_shows_the_score_and_band():
    prompt = _prompt("APP-1004")

    assert "Score: 25 (band APPROVE), from a base of 20." in prompt


def test_risk_scoring_prompt_shows_the_band_limits():
    prompt = _prompt("APP-1004")

    assert "Bands: approve up to 39, refer 40 to 64, deny from 65." in prompt


def test_risk_scoring_prompt_shows_each_factor_with_its_points():
    prompt = _prompt("APP-1004")

    assert (
        '- RF-01 R-ACCIDENT-AT-FAULT "At-fault accidents in the last 36 months": '
        "+12 points, from R-007 (evidence: CLM-88213 /claims/0)"
    ) in prompt


def test_risk_scoring_prompt_shows_negative_points_with_a_minus_sign():
    prompt = _prompt("APP-1004")

    assert (
        '- RF-02 R-SAFETY-5-STAR "5-star overall crash-test rating": '
        "-5 points, from R-010"
    ) in prompt


def test_risk_scoring_prompt_shows_each_fact_with_its_evidence():
    prompt = _prompt("APP-1004")

    assert "- R-007 at_fault_accidents = 1 (evidence: CLM-88213 /claims/0)" in prompt


def test_risk_scoring_prompt_shows_the_knockouts():
    prompt = _prompt("APP-1010")

    assert (
        '- K-DUI-60M "DUI in the last 60 months", from R-003 '
        "(evidence: MVR-OH-MH551908 /violations/0)"
    ) in prompt


def test_risk_scoring_prompt_shows_the_missing_inputs():
    prompt = _prompt("APP-1005")

    assert "Missing scoring inputs: at_fault_accidents, dui_convictions," in prompt


def test_risk_scoring_prompt_shows_each_record_by_its_id():
    prompt = _prompt("APP-1004")

    assert '"CLM-88213": {' in prompt


def test_risk_scoring_prompt_wraps_the_statement_in_tags():
    prompt = _prompt("APP-1004")

    assert (
        "<applicant_statement>\n"
        "Mostly drive to work. Had a minor scrape in a parking lot last year "
        "but it was nothing.\n"
        "</applicant_statement>"
    ) in prompt
