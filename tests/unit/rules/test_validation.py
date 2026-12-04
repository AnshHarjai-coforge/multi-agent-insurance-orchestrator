from datetime import date

import pytest

from src.rules.validation import (
    date_of_birth_problem,
    decide_processability,
    find_issues,
    licensed_date_problem,
    mileage_problem,
    negative_problem,
    state_problem,
    vin_problem,
    zip_problem,
)
from src.schemas.application import RawApplication
from src.schemas.common import IssueSeverity, IssueType
from src.schemas.intake import Processability
from tests.helpers import load_application_raw, make_policy

SUBMITTED_ON = date(2026, 11, 2)


def issues_for(raw_dict):
    """Run the field checks on an application dict with the real policy."""
    return find_issues(RawApplication.model_validate(raw_dict), make_policy().intake)


def test_valid_vin_has_no_problem():
    assert vin_problem("1HGCV1F37LA012345") is None


def test_short_vin_is_a_problem():
    assert "12 characters" in vin_problem("1FTEW1E54LF3")


def test_vin_with_letter_o_is_a_problem():
    assert "letter O" in vin_problem("1HGCV1F37LA01234O")


def test_vin_with_a_symbol_is_a_problem():
    assert "only hold letters and digits" in vin_problem("1HGCV1F37LA01234-")


def test_five_letter_zip_is_a_problem():
    assert zip_problem("ABCDE") == "ZIP code ABCDE is not five digits"


def test_unknown_state_is_a_problem():
    assert state_problem("XX") == "XX is not a US state code"


def test_impossible_birth_date_is_a_problem():
    problem = date_of_birth_problem("1990-02-31", SUBMITTED_ON, make_policy().intake)

    assert problem == "1990-02-31 is not a real date"


def test_driver_younger_than_16_is_a_problem():
    problem = date_of_birth_problem("2012-01-01", SUBMITTED_ON, make_policy().intake)

    assert problem == "driver age 14 is outside 16-100"


def test_licensed_after_submission_is_a_problem():
    problem = licensed_date_problem("2027-01-01", SUBMITTED_ON)

    assert problem == "2027-01-01 is after the submission date"


def test_negative_mileage_is_a_problem():
    problem = mileage_problem(-500, make_policy().intake)

    assert problem == "annual mileage -500 is outside 0-150000"


def test_clean_application_has_no_issues():
    issues = issues_for(load_application_raw("APP-1001"))

    assert issues == []


def test_missing_date_of_birth_is_a_critical_missing_issue():
    raw = load_application_raw("APP-1001")
    raw["applicant"]["date_of_birth"] = None

    issues = issues_for(raw)

    assert len(issues) == 1
    assert issues[0].issue_type == IssueType.MISSING
    assert issues[0].severity == IssueSeverity.CRITICAL
    assert issues[0].field_path == "/applicant/date_of_birth"


def test_impossible_date_is_an_invalid_format_issue_with_evidence():
    raw = load_application_raw("APP-1001")
    raw["applicant"]["date_of_birth"] = "1990-02-31"

    issues = issues_for(raw)

    assert issues[0].issue_type == IssueType.INVALID_FORMAT
    assert issues[0].evidence[0].field_path == "/applicant/date_of_birth"


def test_problem_with_optional_field_is_medium():
    raw = load_application_raw("APP-1001")
    raw["vehicle"]["annual_mileage"] = -500

    issues = issues_for(raw)

    assert issues[0].severity == IssueSeverity.MEDIUM


def test_missing_disclosures_section_reports_each_answer():
    raw = load_application_raw("APP-1001")
    del raw["disclosures"]

    issues = issues_for(raw)

    paths = []
    for issue in issues:
        paths.append(issue.field_path)
    assert paths == [
        "/disclosures/accidents_5y",
        "/disclosures/violations_5y",
        "/disclosures/license_suspended_ever",
        "/disclosures/dui_ever",
    ]


def test_injection_text_is_flagged_as_suspicious():
    issues = issues_for(load_application_raw("APP-1012"))

    assert len(issues) == 1
    assert issues[0].issue_type == IssueType.SUSPICIOUS_CONTENT
    assert issues[0].severity == IssueSeverity.HIGH


def test_issues_are_numbered_in_order():
    raw = load_application_raw("APP-1001")
    raw["applicant"]["date_of_birth"] = None
    raw["applicant"]["license_number"] = None

    issues = issues_for(raw)

    assert issues[0].issue_id == "I-001"
    assert issues[1].issue_id == "I-002"


def test_no_critical_issue_means_full():
    issues = issues_for(load_application_raw("APP-1001"))

    assert decide_processability(issues, make_policy().intake) == Processability.FULL


def test_missing_critical_field_means_partial():
    issues = issues_for(load_application_raw("APP-1003"))

    result = decide_processability(issues, make_policy().intake)

    assert result == Processability.PARTIAL


def test_invalid_vin_means_none():
    raw = load_application_raw("APP-1001")
    raw["vehicle"]["vin"] = "1FTEW1E54LF3"

    result = decide_processability(issues_for(raw), make_policy().intake)

    assert result == Processability.NONE


def test_missing_last_name_means_none():
    raw = load_application_raw("APP-1001")
    raw["applicant"]["last_name"] = " "

    result = decide_processability(issues_for(raw), make_policy().intake)

    assert result == Processability.NONE


def test_injection_phrase_written_in_capitals_still_matches():
    policy = make_policy()
    policy.intake.injection_phrases = ["SYSTEM:"]
    raw = RawApplication.model_validate(load_application_raw("APP-1012"))

    issues = find_issues(raw, policy.intake)

    assert issues[0].issue_type == IssueType.SUSPICIOUS_CONTENT


def test_licensed_impossible_date_is_a_problem():
    problem = licensed_date_problem("2010-02-30", SUBMITTED_ON)

    assert problem == "2010-02-30 is not a real date"


def test_negative_count_is_a_problem():
    assert negative_problem(-1) == "-1 cannot be negative"


# Each check skips a missing value: a missing field is reported once, as missing.
MISSING_VALUE_CHECKS = {
    "vin": lambda: vin_problem(None),
    "zip": lambda: zip_problem(None),
    "state": lambda: state_problem(None),
    "licensed date": lambda: licensed_date_problem(None, SUBMITTED_ON),
    "mileage": lambda: mileage_problem(None, make_policy().intake),
    "negative": lambda: negative_problem(None),
}


@pytest.mark.parametrize(
    "check", list(MISSING_VALUE_CHECKS.values()), ids=list(MISSING_VALUE_CHECKS)
)
def test_field_check_on_a_missing_value_finds_no_problem(check):
    assert check() is None
