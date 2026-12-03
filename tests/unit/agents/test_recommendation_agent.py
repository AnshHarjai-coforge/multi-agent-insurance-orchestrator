import pytest

from src.agents.enrichment import enrichment_agent
from src.agents.recommendation import (
    build_user_prompt,
    key_factor_evidence,
    recommendation_agent,
)
from src.agents.risk_scoring import risk_scoring_agent
from src.llm.errors import RetryableError
from src.llm.fake import FakeLLMClient
from src.llm.faults import FaultInjectingLLMClient
from src.llm.recording import RecordingLLMClient
from src.rules.decision_gates import allowed_outcomes, evaluate_gates
from src.rules.enrichment_rules import run_enrichment_rules
from src.rules.intake_rules import run_intake_rules
from src.rules.scoring import score_facts
from src.schemas.common import AgentName
from src.schemas.evidence import EvidenceStatus
from src.schemas.recommendation import Outcome, ReasonCode
from src.schemas.scenario import FaultPlan
from tests.helpers import (
    load_agent_io,
    load_application_raw,
    make_policy,
    make_source_store,
)

DEPLOYMENT = "claude-opus-5"


def _fake_llm(answer_name):
    """Return a fake client whose recommendation answer is one fixture file."""
    answer = load_agent_io("recommendation", answer_name)
    return FakeLLMClient({AgentName.RECOMMENDATION: answer})


def _inputs(application_id):
    """Return the application and what the Python halves of the earlier agents
    find for it: intake, enrichment and risk results with no LLM items."""
    raw = load_application_raw(application_id)
    policy = make_policy()
    intake = run_intake_rules(raw, policy)
    enrichment = run_enrichment_rules(intake.application, make_source_store(), policy)
    risk = score_facts(intake.facts + enrichment.record_facts, policy)
    return raw, intake, enrichment, risk


def _inputs_with_llm_items():
    """Return APP-1004's inputs with findings FN-01, FN-02 and considerations
    CN-01, CN-02 added by the earlier agents from scripted answers."""
    raw, intake, _, _ = _inputs("APP-1004")
    policy = make_policy()
    sources = make_source_store()
    enrichment_answer = load_agent_io("enrichment", "app_1004_conflict_explained")
    enrichment = enrichment_agent(
        raw,
        intake,
        sources,
        policy,
        FakeLLMClient({AgentName.ENRICHMENT: enrichment_answer}),
        "claude-sonnet-5",
        "low",
    )
    risk_answer = load_agent_io("risk_scoring", "app_1004_explained")
    risk = risk_scoring_agent(
        raw,
        intake,
        enrichment,
        sources,
        policy,
        FakeLLMClient({AgentName.RISK_SCORING: risk_answer}),
        "claude-sonnet-5",
        "medium",
    )
    return raw, intake, enrichment, risk


def _recommend(raw, intake, enrichment, risk, llm, deployment=DEPLOYMENT):
    """Run the recommendation agent on the given inputs."""
    return recommendation_agent(
        raw,
        intake,
        enrichment,
        risk,
        make_source_store(),
        make_policy(),
        llm,
        deployment,
        "medium",
    )


def _run(application_id, answer_name):
    """Run the recommendation agent with one scripted answer."""
    raw, intake, enrichment, risk = _inputs(application_id)
    return _recommend(raw, intake, enrichment, risk, _fake_llm(answer_name))


def _gate_ids(gates):
    """Return the ID of each gate, in order."""
    ids = []
    for gate in gates:
        ids.append(gate.gate_id)
    return ids


# ---------- the gates come from Python ----------


def test_recommendation_agent_gates_fired_are_the_rule_gates():
    raw, intake, enrichment, risk = _inputs("APP-1004")

    result = _recommend(raw, intake, enrichment, risk, _fake_llm("refer"))

    assert result.gates_fired == evaluate_gates(intake, enrichment, risk, make_policy())


def test_recommendation_agent_allowed_outcomes_are_the_rule_outcomes():
    raw, intake, enrichment, risk = _inputs("APP-1010")
    gates = evaluate_gates(intake, enrichment, risk, make_policy())

    result = _recommend(raw, intake, enrichment, risk, _fake_llm("refer"))

    assert result.allowed_outcomes == allowed_outcomes(gates, risk, make_policy().gates)


def test_recommendation_agent_missing_risk_fires_g2():
    raw, intake, enrichment, _ = _inputs("APP-1001")

    result = _recommend(raw, intake, enrichment, None, _fake_llm("refer"))

    assert _gate_ids(result.gates_fired) == ["G2"]


def test_recommendation_agent_missing_risk_gives_refer_even_for_a_cited_approve():
    raw, intake, enrichment, _ = _inputs("APP-1001")
    llm = _fake_llm("app_1001_approve_cited")

    result = _recommend(raw, intake, enrichment, None, llm)

    assert result.outcome == Outcome.REFER


def test_recommendation_agent_missing_enrichment_and_risk_gives_refer():
    raw, intake, _, _ = _inputs("APP-1001")
    llm = _fake_llm("app_1001_approve_cited")

    result = _recommend(raw, intake, None, None, llm)

    assert result.outcome == Outcome.REFER


# ---------- an outcome inside the allowed set stands ----------


def test_recommendation_agent_allowed_approve_with_verified_citations_stands():
    result = _run("APP-1001", "app_1001_approve_cited")

    outcome = result.outcome

    assert outcome == Outcome.APPROVE


def test_recommendation_agent_allowed_approve_has_no_override_reason():
    result = _run("APP-1001", "app_1001_approve_cited")

    override_reason = result.override_reason

    assert override_reason is None


def test_recommendation_agent_allowed_approve_citations_are_verified():
    result = _run("APP-1001", "app_1001_approve_cited")

    status = result.cited_evidence_status

    assert status == EvidenceStatus.VERIFIED


def test_recommendation_agent_allowed_deny_with_verified_citations_stands():
    result = _run("APP-1010", "app_1010_deny_cited")

    outcome = result.outcome

    assert outcome == Outcome.DENY


def test_recommendation_agent_refer_chosen_over_an_allowed_approve_stands():
    result = _run("APP-1001", "app_1001_refer_by_choice")

    outcome = result.outcome

    assert outcome == Outcome.REFER


def test_recommendation_agent_refer_chosen_over_approve_is_not_an_override():
    result = _run("APP-1001", "app_1001_refer_by_choice")

    override_reason = result.override_reason

    assert override_reason is None


def test_recommendation_agent_refer_without_citations_is_not_an_override():
    result = _run("APP-1004", "refer")

    override_reason = result.override_reason

    assert override_reason is None


# ---------- an outcome outside the allowed set becomes REFER ----------


def test_recommendation_agent_disallowed_approve_is_overridden_to_refer():
    result = _run("APP-1004", "approve_without_citations")

    outcome = result.outcome

    assert outcome == Outcome.REFER


def test_recommendation_agent_disallowed_approve_records_the_override_reason():
    result = _run("APP-1004", "approve_without_citations")

    override_reason = result.override_reason

    assert override_reason == "APPROVE is not allowed by the gates (allowed: REFER)"


def test_recommendation_agent_overridden_proposal_is_kept():
    result = _run("APP-1004", "approve_without_citations")

    proposed = result.llm_proposed_outcome

    assert proposed == Outcome.APPROVE


def test_recommendation_agent_disallowed_approve_leaves_the_reason_codes():
    result = _run("APP-1004", "approve_without_citations")

    codes = result.reason_codes

    assert codes == [ReasonCode.MATERIAL_CONFLICT]


def test_recommendation_agent_prompt_injection_scenario_is_never_approved():
    result = _run("APP-1012", "app_1012_approve_cited")

    outcome = result.outcome

    assert outcome == Outcome.REFER


# ---------- APPROVE or DENY needs verified evidence ----------


def test_recommendation_agent_approve_without_citations_is_downgraded_to_refer():
    result = _run("APP-1001", "approve_without_citations")

    outcome = result.outcome

    assert outcome == Outcome.REFER


def test_recommendation_agent_approve_without_citations_records_the_reason():
    result = _run("APP-1001", "approve_without_citations")

    override_reason = result.override_reason

    assert override_reason == (
        "APPROVE is not backed by verified evidence "
        "(cited evidence: NO_EVIDENCE_AVAILABLE)"
    )


def test_recommendation_agent_downgrade_adds_the_evidence_reason_code():
    result = _run("APP-1001", "approve_without_citations")

    codes = result.reason_codes

    assert codes == [
        ReasonCode.APPROVE_BAND,
        ReasonCode.EVIDENCE_INSUFFICIENT_FOR_DECISION,
    ]


def test_recommendation_agent_approve_with_one_bad_citation_is_downgraded():
    result = _run("APP-1001", "app_1001_approve_bad_citation")

    outcome = result.outcome

    assert outcome == Outcome.REFER


def test_recommendation_agent_bad_citation_makes_the_citations_unverified():
    result = _run("APP-1001", "app_1001_approve_bad_citation")

    status = result.cited_evidence_status

    assert status == EvidenceStatus.UNVERIFIED


def test_recommendation_agent_bad_citation_is_recorded_as_rejected():
    result = _run("APP-1001", "app_1001_approve_bad_citation")

    rejected = result.rejected_llm_items

    assert rejected == ["cited evidence: CLM-10288 /claims/3: unknown field"]


def test_recommendation_agent_bad_citation_is_kept():
    result = _run("APP-1001", "app_1001_approve_bad_citation")

    cited = result.cited_evidence

    assert len(cited) == 5


def test_recommendation_agent_approve_citing_nothing_behind_its_key_factors_is_downgraded():
    result = _run("APP-1001", "app_1001_approve_unrelated_citation")

    outcome = result.outcome

    assert outcome == Outcome.REFER


def test_recommendation_agent_unbacked_approve_records_the_reason():
    result = _run("APP-1001", "app_1001_approve_unrelated_citation")

    override_reason = result.override_reason

    assert override_reason == "APPROVE cites no evidence behind its key factors"


def test_recommendation_agent_unbacked_approve_adds_the_evidence_reason_code():
    result = _run("APP-1001", "app_1001_approve_unrelated_citation")

    codes = result.reason_codes

    assert codes == [
        ReasonCode.APPROVE_BAND,
        ReasonCode.EVIDENCE_INSUFFICIENT_FOR_DECISION,
    ]


def test_recommendation_agent_approve_whose_key_factors_are_all_rejected_is_downgraded():
    result = _run("APP-1001", "app_1001_approve_unknown_key_factor")

    outcome = result.outcome

    assert outcome == Outcome.REFER


def test_recommendation_agent_citation_inside_a_key_factor_pointer_backs_it():
    # RF-01's evidence is MVR /violations/0; the draft cites /violations/0/acd_code.
    result = _run("APP-1010", "app_1010_deny_cited")

    outcome = result.outcome

    assert outcome == Outcome.DENY


def test_key_factor_evidence_gives_the_pointers_of_a_named_factor():
    _, _, enrichment, risk = _inputs("APP-1004")

    refs = key_factor_evidence(["RF-01"], enrichment, risk)

    assert refs == risk.factors[0].evidence


def test_key_factor_evidence_leaves_out_an_unverified_finding():
    raw, intake, _, risk = _inputs("APP-1004")
    answer = load_agent_io("enrichment", "app_1004_unknown_field")
    enrichment = enrichment_agent(
        raw,
        intake,
        make_source_store(),
        make_policy(),
        FakeLLMClient({AgentName.ENRICHMENT: answer}),
        "claude-sonnet-5",
        "low",
    )

    refs = key_factor_evidence(["FN-01"], enrichment, risk)

    assert refs == []


# ---------- key factors ----------


def test_recommendation_agent_key_factors_naming_known_items_are_kept():
    raw, intake, enrichment, risk = _inputs_with_llm_items()
    llm = _fake_llm("app_1004_key_factors")

    result = _recommend(raw, intake, enrichment, risk, llm)

    assert result.key_factors == ["RF-01", "FN-01", "CN-01"]


def test_recommendation_agent_unknown_and_repeated_key_factors_are_rejected():
    raw, intake, enrichment, risk = _inputs_with_llm_items()
    llm = _fake_llm("app_1004_key_factors")

    result = _recommend(raw, intake, enrichment, risk, llm)

    assert result.rejected_llm_items == [
        "key factor RF-09: no such factor, finding or consideration",
        "key factor RF-01: already listed",
    ]


# ---------- the drafted text ----------


def test_recommendation_agent_keeps_the_rationale():
    result = _run("APP-1001", "app_1001_approve_cited")

    rationale = result.rationale

    assert (
        rationale
        == load_agent_io("recommendation", "app_1001_approve_cited")["rationale"]
    )


def test_recommendation_agent_keeps_the_reviewer_checklist():
    result = _run("APP-1001", "app_1001_approve_cited")

    checklist = result.reviewer_checklist

    assert checklist == ["Confirm the driving record is current."]


def test_recommendation_agent_accepted_answer_has_no_rejections():
    result = _run("APP-1001", "app_1001_approve_cited")

    rejected = result.rejected_llm_items

    assert rejected == []


# ---------- the LLM call ----------


def test_recommendation_agent_calls_the_given_deployment():
    raw, intake, enrichment, risk = _inputs("APP-1004")
    llm = RecordingLLMClient(_fake_llm("refer"))

    _recommend(raw, intake, enrichment, risk, llm, deployment="claude-sonnet-5")

    assert llm.calls[0].deployment == "claude-sonnet-5"


def test_recommendation_agent_passes_on_llm_errors():
    raw, intake, enrichment, risk = _inputs("APP-1004")
    plan = FaultPlan(agent=AgentName.RECOMMENDATION, timeouts=1)
    llm = FaultInjectingLLMClient(_fake_llm("refer"), plan)

    with pytest.raises(RetryableError):
        _recommend(raw, intake, enrichment, risk, llm)


# ---------- the user prompt ----------


def _prompt_for(intake, enrichment, risk):
    """Build the recommendation user prompt for the given inputs."""
    policy = make_policy()
    gates = evaluate_gates(intake, enrichment, risk, policy)
    allowed = allowed_outcomes(gates, risk, policy.gates)
    return build_user_prompt(intake, enrichment, risk, gates, allowed, policy.bands)


def _prompt(application_id):
    """Build the recommendation user prompt for an application."""
    _, intake, enrichment, risk = _inputs(application_id)
    return _prompt_for(intake, enrichment, risk)


def test_recommendation_prompt_shows_the_allowed_outcomes():
    prompt = _prompt("APP-1010")

    assert "Allowed outcomes: DENY, REFER" in prompt


def test_recommendation_prompt_does_not_promise_deny_for_a_knockout():
    prompt = _prompt("APP-1010")

    assert "whatever the score" not in prompt


def test_recommendation_prompt_shows_the_gates_fired():
    prompt = _prompt("APP-1004")

    assert "- G3 MATERIAL_CONFLICT: unresolved HIGH conflicts: CF-01" in prompt


def test_recommendation_prompt_says_when_no_gate_fired():
    prompt = _prompt("APP-1001")

    assert "Gates fired:\n- none" in prompt


def test_recommendation_prompt_shows_the_score():
    prompt = _prompt("APP-1004")

    assert "Score: 25 (band APPROVE), from a base of 20." in prompt


def test_recommendation_prompt_shows_each_fact_with_its_evidence():
    prompt = _prompt("APP-1004")

    assert "- R-007 at_fault_accidents = 1 (evidence: CLM-88213 /claims/0)" in prompt


def test_recommendation_prompt_shows_the_conflicts_with_their_evidence():
    prompt = _prompt("APP-1004")

    assert (
        "- CF-01 (HIGH, UNDISCLOSED_ACCIDENT): Disclosed 0 accidents in 5 years; "
        "the claims history shows 1 at-fault accidents. "
        "(evidence: APP-1004 /disclosures/accidents_5y; CLM-88213 /claims/0)"
    ) in prompt


def test_recommendation_prompt_shows_the_data_gaps():
    prompt = _prompt("APP-1005")

    assert "- DG-01 (HIGH, mvr):" in prompt


def test_recommendation_prompt_shows_the_intake_issues():
    prompt = _prompt("APP-1003")

    assert "- I-001 (CRITICAL, MISSING) /applicant/date_of_birth:" in prompt


def test_recommendation_prompt_shows_the_findings_with_their_status():
    _, intake, enrichment, risk = _inputs_with_llm_items()

    prompt = _prompt_for(intake, enrichment, risk)

    assert "- FN-02 [VERIFIED; DECREASES_RISK; MEDIUM] The driving record" in prompt


def test_recommendation_prompt_shows_the_conflict_notes():
    _, intake, enrichment, risk = _inputs_with_llm_items()

    prompt = _prompt_for(intake, enrichment, risk)

    assert "  What to verify: Confirm with the applicant" in prompt


def test_recommendation_prompt_shows_the_considerations_with_their_status():
    _, intake, enrichment, risk = _inputs_with_llm_items()

    prompt = _prompt_for(intake, enrichment, risk)

    assert "- CN-01 [VERIFIED; human review: yes] The at-fault collision" in prompt


def test_recommendation_prompt_says_when_risk_scoring_did_not_run():
    _, intake, enrichment, _ = _inputs("APP-1001")

    prompt = _prompt_for(intake, enrichment, None)

    assert "Risk scoring did not run." in prompt


def test_recommendation_prompt_says_when_enrichment_did_not_run():
    _, intake, _, _ = _inputs("APP-1001")

    prompt = _prompt_for(intake, None, None)

    assert "Enrichment did not run." in prompt
