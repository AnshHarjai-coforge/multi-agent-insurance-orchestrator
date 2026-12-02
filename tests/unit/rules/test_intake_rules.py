from src.rules.intake_rules import run_intake_rules
from src.schemas.common import IssueType
from src.schemas.intake import Processability
from tests.helpers import load_application_raw, make_policy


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
