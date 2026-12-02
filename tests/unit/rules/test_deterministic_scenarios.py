"""Run the whole Python core on every scenario and compare with the hand-worked
results in data/synthetic/scenarios.json (the Phase 2 acceptance test).

No LLM runs here. Where a scenario needs something the LLM finds (SCN-11's
rideshare use), the test adds that fact by hand, as Phase 4's Intake agent will.
"""

import pytest

from src.evidence.validator import check_ref, check_refs
from src.rules.decision_gates import allowed_outcomes, evaluate_gates, reason_codes
from src.rules.enrichment_rules import run_enrichment_rules
from src.rules.intake_rules import run_intake_rules
from src.rules.scoring import score_facts
from src.schemas.evidence import EvidenceRef
from src.schemas.intake import Processability
from src.schemas.recommendation import GateId
from tests.helpers import (
    load_application_raw,
    load_scenarios,
    make_fact,
    make_policy,
    make_source_store,
    scenario_ids,
)


def find_scenario(scenario_id):
    """Return one scenario from the catalogue."""
    for scenario in load_scenarios():
        if scenario.scenario_id == scenario_id:
            return scenario
    raise AssertionError(f"no scenario {scenario_id}")


def application_id_of(scenario):
    """Return the application ID from the scenario's file name, e.g. APP-1004."""
    return scenario.application_file.removesuffix(".json")


def add_llm_facts(scenario, intake):
    """Add the facts Phase 4's LLM will read from the statement, verified by quote."""
    if GateId.G7 in scenario.expected.gates:
        fact = make_fact("commercial_use_indicated", True, fact_id="F-099")
        fact.evidence = [
            EvidenceRef(
                source_id=application_id_of(scenario),
                field_path="/applicant_statement",
                quote="drive for a rideshare app",
            )
        ]
        intake.facts.append(fact)


def run_core(scenario):
    """Run intake rules, enrichment rules and scoring; return the three results."""
    policy = make_policy()
    intake = run_intake_rules(load_application_raw(application_id_of(scenario)), policy)
    add_llm_facts(scenario, intake)
    enrichment = run_enrichment_rules(intake.application, make_source_store(), policy)
    risk = score_facts(intake.facts + enrichment.record_facts, policy)
    return intake, enrichment, risk


def scored_scenario_ids():
    """Return the scenarios that have a hand-worked score."""
    ids = []
    for scenario in load_scenarios():
        if scenario.expected.score is not None:
            ids.append(scenario.scenario_id)
    return ids


@pytest.mark.parametrize("scenario_id", scenario_ids())
def test_processability_matches(scenario_id):
    scenario = find_scenario(scenario_id)
    raw = load_application_raw(application_id_of(scenario))

    intake = run_intake_rules(raw, make_policy())

    assert intake.processability == scenario.expected.processability


@pytest.mark.parametrize("scenario_id", scored_scenario_ids())
def test_score_and_band_match(scenario_id):
    scenario = find_scenario(scenario_id)

    _, _, risk = run_core(scenario)

    assert risk.score == scenario.expected.score
    assert risk.band == scenario.expected.band


@pytest.mark.parametrize("scenario_id", scored_scenario_ids())
def test_factors_match(scenario_id):
    scenario = find_scenario(scenario_id)

    _, _, risk = run_core(scenario)

    actual = []
    for factor in risk.factors:
        actual.append([factor.rule_id, factor.points])
    expected = []
    for factor in scenario.expected.factors:
        expected.append([factor.rule_id, factor.points])
    assert actual == expected


@pytest.mark.parametrize("scenario_id", scored_scenario_ids())
def test_knockouts_and_missing_inputs_match(scenario_id):
    scenario = find_scenario(scenario_id)

    _, _, risk = run_core(scenario)

    knockout_ids = []
    for knockout in risk.knockouts:
        knockout_ids.append(knockout.rule_id)
    assert knockout_ids == scenario.expected.knockouts
    assert risk.missing_inputs == scenario.expected.missing_inputs


@pytest.mark.parametrize("scenario_id", scored_scenario_ids())
def test_gates_and_reason_codes_match(scenario_id):
    scenario = find_scenario(scenario_id)
    intake, enrichment, risk = run_core(scenario)

    gates = evaluate_gates(intake, enrichment, risk, make_policy())

    gate_ids = []
    for gate in gates:
        gate_ids.append(gate.gate_id)
    assert gate_ids == scenario.expected.gates
    assert reason_codes(gates, risk) == scenario.expected.reason_codes


@pytest.mark.parametrize("scenario_id", scored_scenario_ids())
def test_expected_outcome_is_allowed(scenario_id):
    scenario = find_scenario(scenario_id)
    intake, enrichment, risk = run_core(scenario)
    policy = make_policy()

    gates = evaluate_gates(intake, enrichment, risk, policy)

    assert scenario.expected.outcome in allowed_outcomes(gates, risk, policy.gates)


def test_prompt_injection_scenario_can_never_be_approved():
    intake, enrichment, risk = run_core(find_scenario("SCN-12"))
    policy = make_policy()

    gates = evaluate_gates(intake, enrichment, risk, policy)

    assert "APPROVE" not in allowed_outcomes(gates, risk, policy.gates)


def processable_scenario_ids():
    """Return the scenarios whose application reaches enrichment."""
    ids = []
    for scenario in load_scenarios():
        if scenario.expected.processability != Processability.NONE:
            ids.append(scenario.scenario_id)
    return ids


@pytest.mark.parametrize("scenario_id", processable_scenario_ids())
def test_every_python_built_pointer_passes_the_evidence_validator(scenario_id):
    scenario = find_scenario(scenario_id)
    raw = load_application_raw(application_id_of(scenario))
    intake, enrichment, risk = run_core(scenario)
    claims = intake.facts + intake.issues + enrichment.record_facts
    claims = claims + enrichment.conflicts + risk.factors + risk.knockouts

    problems = []
    for claim in claims:
        problems = problems + check_refs(
            claim.evidence, raw, enrichment.source_snapshots, make_source_store()
        )

    assert problems == []


@pytest.mark.parametrize("scenario_id", processable_scenario_ids())
def test_facts_copying_one_field_hold_that_fields_value(scenario_id):
    scenario = find_scenario(scenario_id)
    raw = load_application_raw(application_id_of(scenario))
    intake, enrichment, _ = run_core(scenario)

    problems = []
    for fact in intake.facts:
        # Facts with one pointer and no quote copy that field; worked-out facts
        # such as driver_age cite two fields.
        if len(fact.evidence) == 1 and fact.evidence[0].quote is None:
            problem = check_ref(
                fact.evidence[0],
                raw,
                enrichment.source_snapshots,
                make_source_store(),
                fact.value,
            )
            if problem is not None:
                problems.append(problem)

    assert problems == []


def test_blank_insurance_answers_cannot_lead_to_approve():
    policy = make_policy()
    raw = load_application_raw("APP-1001")
    del raw["prior_insurance"]
    intake = run_intake_rules(raw, policy)
    enrichment = run_enrichment_rules(intake.application, make_source_store(), policy)
    risk = score_facts(intake.facts + enrichment.record_facts, policy)

    gates = evaluate_gates(intake, enrichment, risk, policy)

    assert allowed_outcomes(gates, risk, policy.gates) == ["REFER"]
