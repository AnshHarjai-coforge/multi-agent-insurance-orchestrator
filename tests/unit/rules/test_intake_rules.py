from src.rules.intake_rules import run_intake_rules
from src.schemas.common import IssueType
from src.schemas.intake import Processability
from tests.helpers import find_fact, load_application_raw, make_policy


def fact_values(result):
    """Return the intake facts as a plain name -> value dict."""
    values = {}
    for fact in result.facts:
        values[fact.name] = fact.value
    return values


def test_clean_application_is_full_with_normalized_vin():
    raw = load_application_raw("APP-1004")
    raw["vehicle"]["vin"] = " 1hgcv1f37la012345 "

    result = run_intake_rules(raw, make_policy())

    assert result.processability == Processability.FULL
    assert result.application.vehicle.vin == "1HGCV1F37LA012345"


def test_facts_hold_derived_age_and_years_licensed():
    result = run_intake_rules(load_application_raw("APP-1004"), make_policy())

    values = fact_values(result)

    assert values["driver_age"] == 35
    assert values["years_licensed"] == 18


def test_facts_cite_the_application_field_they_copy():
    result = run_intake_rules(load_application_raw("APP-1004"), make_policy())

    mileage_facts = []
    for fact in result.facts:
        if fact.name == "annual_mileage":
            mileage_facts.append(fact)

    assert mileage_facts[0].evidence[0].source_id == "APP-1004"
    assert mileage_facts[0].evidence[0].field_path == "/vehicle/annual_mileage"


def test_fact_ids_are_numbered_from_f_001():
    result = run_intake_rules(load_application_raw("APP-1004"), make_policy())

    assert result.facts[0].fact_id == "F-001"
    assert result.facts[1].fact_id == "F-002"


def test_lapse_over_the_limit_means_no_prior_insurance():
    raw = load_application_raw("APP-1004")
    raw["prior_insurance"]["lapse_days"] = 45

    result = run_intake_rules(raw, make_policy())

    assert fact_values(result)["has_prior_insurance"] is False


def test_missing_date_of_birth_gives_partial_without_age_fact():
    result = run_intake_rules(load_application_raw("APP-1003"), make_policy())

    assert result.processability == Processability.PARTIAL
    assert "driver_age" not in fact_values(result)


def test_malformed_application_is_none_without_facts():
    result = run_intake_rules(load_application_raw("APP-1009"), make_policy())

    assert result.processability == Processability.NONE
    assert result.application is None
    assert result.facts == []


def test_broken_structure_is_none_with_critical_issues():
    raw = {"application_id": "APP-9001", "applicant": {}, "vehicle": {}}

    result = run_intake_rules(raw, make_policy())

    assert result.processability == Processability.NONE
    assert result.issues[0].issue_type == IssueType.MISSING
    assert result.issues[0].field_path == "/submitted_at"


def test_not_insured_now_means_no_prior_insurance_even_without_a_lapse():
    raw = load_application_raw("APP-1004")
    raw["prior_insurance"]["currently_insured"] = False
    raw["prior_insurance"]["lapse_days"] = None

    result = run_intake_rules(raw, make_policy())

    assert fact_values(result)["has_prior_insurance"] is False


def test_not_insured_now_cites_only_the_insured_answer():
    raw = load_application_raw("APP-1004")
    raw["prior_insurance"]["currently_insured"] = False

    result = run_intake_rules(raw, make_policy())

    fact = find_fact(result.facts, "has_prior_insurance")
    assert len(fact.evidence) == 1
    assert fact.evidence[0].field_path == "/prior_insurance/currently_insured"


def test_missing_insurance_section_gives_no_prior_insurance_fact():
    raw = load_application_raw("APP-1004")
    del raw["prior_insurance"]

    result = run_intake_rules(raw, make_policy())

    assert "has_prior_insurance" not in fact_values(result)


def test_missing_field_gives_no_fact():
    raw = load_application_raw("APP-1004")
    del raw["vehicle"]["annual_mileage"]

    result = run_intake_rules(raw, make_policy())

    assert "annual_mileage" not in fact_values(result)


def test_unknown_lapse_gives_no_prior_insurance_fact():
    # Scoring then lists it as a missing input, which sends the case to a human.
    raw = load_application_raw("APP-1004")
    raw["prior_insurance"]["lapse_days"] = None

    result = run_intake_rules(raw, make_policy())

    assert "has_prior_insurance" not in fact_values(result)


def test_no_disclosures_section_gives_no_disclosure_facts():
    raw = load_application_raw("APP-1004")
    del raw["disclosures"]

    result = run_intake_rules(raw, make_policy())

    assert "disclosed_accidents_5y" not in fact_values(result)
