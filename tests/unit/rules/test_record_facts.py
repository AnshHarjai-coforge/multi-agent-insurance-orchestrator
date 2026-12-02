from datetime import date

from src.rules.record_facts import (
    add_claims_facts,
    add_license_facts,
    add_vehicle_facts,
    add_violation_facts,
    in_window,
    months_before,
)
from src.schemas.sources import (
    Claim,
    ClaimStatus,
    ClaimType,
    FaultCode,
    LicenseStatus,
    SubjectRole,
    SuspensionType,
    Violation,
)
from tests.helpers import find_fact, make_policy, make_source_store

SUBMITTED_ON = date(2026, 11, 2)


def make_claim(date_of_loss, fault, amount_paid):
    """Return one collision claim with the given date, fault and amount."""
    return Claim(
        claim_number="C-1",
        date_of_loss=date_of_loss,
        claim_type=ClaimType.COLLISION,
        fault=fault,
        amount_paid=amount_paid,
        status=ClaimStatus.CLOSED,
        subject_role=SubjectRole.VEHICLE_OPERATOR,
        vin=None,
    )


def make_violation(violation_date, acd_code):
    """Return one violation with the given date and AAMVA code."""
    return Violation(
        violation_date=violation_date,
        conviction_date=None,
        acd_code=acd_code,
        description="test",
        state_points=2,
    )


def mvr_with_violations(violations):
    """Return APP-1004's clean driving record with these violations on it."""
    mvr = make_source_store().find_mvr("RE447192", "OH")
    return mvr.model_copy(update={"violations": violations})


def claims_with(claims):
    """Return APP-1004's claims history holding only these claims."""
    record = make_source_store().find_claims("RE447192", date(1991, 6, 3))
    return record.model_copy(update={"claims": claims})


def test_months_before_goes_back_across_a_year_end():
    assert months_before(date(2026, 2, 15), 3) == date(2025, 11, 15)


def test_months_before_uses_last_day_of_a_shorter_month():
    assert months_before(date(2026, 3, 31), 1) == date(2026, 2, 28)


def test_event_exactly_36_months_ago_is_in_window():
    assert in_window(date(2023, 11, 2), SUBMITTED_ON, 36)


def test_event_one_day_older_than_36_months_is_outside():
    assert not in_window(date(2023, 11, 1), SUBMITTED_ON, 36)


def test_event_after_submission_is_outside():
    assert not in_window(date(2026, 11, 3), SUBMITTED_ON, 36)


def test_violations_split_into_minor_and_major():
    mvr = mvr_with_violations(
        [
            make_violation(date(2025, 1, 1), "S93"),
            make_violation(date(2025, 2, 1), "M84"),
        ]
    )
    facts = []

    add_violation_facts(facts, mvr, SUBMITTED_ON, make_policy().history)

    assert find_fact(facts, "minor_violations").value == 1
    assert find_fact(facts, "major_violations").value == 1
    assert find_fact(facts, "dui_convictions").value == 0


def test_dui_counts_as_major_and_as_dui():
    mvr = mvr_with_violations([make_violation(date(2025, 1, 10), "A21")])
    facts = []

    add_violation_facts(facts, mvr, SUBMITTED_ON, make_policy().history)

    assert find_fact(facts, "major_violations").value == 1
    assert find_fact(facts, "dui_convictions").value == 1


def test_minor_violation_older_than_36_months_is_not_counted():
    mvr = mvr_with_violations([make_violation(date(2022, 6, 14), "S93")])
    facts = []

    add_violation_facts(facts, mvr, SUBMITTED_ON, make_policy().history)

    assert find_fact(facts, "minor_violations").value == 0


def test_major_violation_four_years_old_still_counts():
    mvr = mvr_with_violations([make_violation(date(2022, 12, 1), "M84")])
    facts = []

    add_violation_facts(facts, mvr, SUBMITTED_ON, make_policy().history)

    assert find_fact(facts, "major_violations").value == 1


def test_counted_violation_cites_its_entry():
    mvr = mvr_with_violations([make_violation(date(2025, 1, 1), "S93")])
    facts = []

    add_violation_facts(facts, mvr, SUBMITTED_ON, make_policy().history)

    evidence = find_fact(facts, "minor_violations").evidence
    assert evidence[0].source_id == "MVR-OH-RE447192"
    assert evidence[0].field_path == "/violations/0"


def test_zero_count_cites_the_whole_list():
    facts = []

    add_violation_facts(
        facts, mvr_with_violations([]), SUBMITTED_ON, make_policy().history
    )

    evidence = find_fact(facts, "minor_violations").evidence
    assert evidence[0].field_path == "/violations"


def test_driving_suspension_sets_the_driving_flag_only():
    mvr = mvr_with_violations([]).model_copy(
        update={
            "license_status": LicenseStatus.SUSPENDED,
            "suspension_type": SuspensionType.DRIVING,
        }
    )
    facts = []

    add_license_facts(facts, mvr)

    assert find_fact(facts, "license_status").value == "SUSPENDED"
    assert find_fact(facts, "license_suspended_for_driving").value is True
    assert find_fact(facts, "license_suspended_administrative").value is False


def test_administrative_suspension_sets_the_administrative_flag_only():
    mvr = mvr_with_violations([]).model_copy(
        update={
            "license_status": LicenseStatus.SUSPENDED,
            "suspension_type": SuspensionType.ADMINISTRATIVE,
        }
    )
    facts = []

    add_license_facts(facts, mvr)

    assert find_fact(facts, "license_suspended_for_driving").value is False
    assert find_fact(facts, "license_suspended_administrative").value is True


def test_at_fault_claim_counts_as_accident_not_as_other_claim():
    claims = claims_with([make_claim(date(2025, 9, 14), FaultCode.AT_FAULT, 6840)])
    facts = []

    add_claims_facts(facts, claims, SUBMITTED_ON, make_policy().history)

    assert find_fact(facts, "at_fault_accidents").value == 1
    assert find_fact(facts, "other_paid_claims").value == 0


def test_partly_at_fault_claim_counts_as_accident():
    claims = claims_with(
        [make_claim(date(2025, 9, 14), FaultCode.PARTLY_AT_FAULT, 3000)]
    )
    facts = []

    add_claims_facts(facts, claims, SUBMITTED_ON, make_policy().history)

    assert find_fact(facts, "at_fault_accidents").value == 1


def test_not_at_fault_paid_claim_counts_as_other_claim():
    claims = claims_with([make_claim(date(2025, 5, 20), FaultCode.NOT_AT_FAULT, 2300)])
    facts = []

    add_claims_facts(facts, claims, SUBMITTED_ON, make_policy().history)

    assert find_fact(facts, "at_fault_accidents").value == 0
    assert find_fact(facts, "other_paid_claims").value == 1


def test_claim_paying_the_minimum_or_less_is_ignored():
    claims = claims_with([make_claim(date(2025, 9, 14), FaultCode.AT_FAULT, 1000)])
    facts = []

    add_claims_facts(facts, claims, SUBMITTED_ON, make_policy().history)

    assert find_fact(facts, "at_fault_accidents").value == 0


def test_unrated_vehicle_has_no_safety_rating_fact():
    vehicle = make_source_store().find_vehicle("1HGCV1F37LA012345")
    unrated = vehicle.model_copy(update={"ncap_overall_rating": None})
    facts = []

    add_vehicle_facts(facts, unrated)

    names = []
    for fact in facts:
        names.append(fact.name)
    assert names == ["vehicle_engine_hp", "vehicle_theft_index"]
