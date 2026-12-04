from datetime import date

from src.rules.conflicts import find_conflicts, same_name
from src.schemas.enrichment import ConflictSeverity, ConflictType
from src.schemas.sources import LicenseStatus, SuspensionType
from tests.helpers import make_normalized_application, make_policy, make_source_store


def conflicts_for(application, mvr=None, claims=None, vehicle=None):
    """Run every conflict check with the real policy."""
    policy = make_policy()
    return find_conflicts(
        application, mvr, claims, vehicle, policy.history, policy.conflict_severity
    )


def records_for_app_1004():
    """Return the MVR, claims and vehicle records found for APP-1004."""
    store = make_source_store()
    mvr = store.find_mvr("RE447192", "OH")
    claims = store.find_claims("RE447192", date(1991, 6, 3))
    vehicle = store.find_vehicle("1HGCV1F37LA012345")
    return mvr, claims, vehicle


def test_undisclosed_at_fault_claim_is_a_high_conflict():
    mvr, claims, vehicle = records_for_app_1004()

    conflicts = conflicts_for(
        make_normalized_application("APP-1004"), mvr, claims, vehicle
    )

    assert len(conflicts) == 1
    assert conflicts[0].conflict_type == ConflictType.UNDISCLOSED_ACCIDENT
    assert conflicts[0].severity == ConflictSeverity.HIGH


def test_conflict_cites_both_the_disclosure_and_the_claim():
    mvr, claims, vehicle = records_for_app_1004()

    conflicts = conflicts_for(
        make_normalized_application("APP-1004"), mvr, claims, vehicle
    )

    evidence = conflicts[0].evidence
    assert evidence[0].source_id == "APP-1004"
    assert evidence[0].field_path == "/disclosures/accidents_5y"
    assert evidence[1].source_id == "CLM-88213"
    assert evidence[1].field_path == "/claims/0"


def test_honest_disclosure_gives_no_conflict():
    application = make_normalized_application("APP-1004")
    application.disclosures.accidents_5y = 1
    mvr, claims, vehicle = records_for_app_1004()

    conflicts = conflicts_for(application, mvr, claims, vehicle)

    assert conflicts == []


def test_conflict_checks_skip_records_that_were_not_found():
    conflicts = conflicts_for(make_normalized_application("APP-1004"))

    assert conflicts == []


def test_undisclosed_violation_is_a_medium_conflict():
    application = make_normalized_application("APP-1006")
    store = make_source_store()
    mvr = store.find_mvr("RK563018", "OH")
    application.disclosures.violations_5y = 1

    conflicts = conflicts_for(application, mvr=mvr)

    assert conflicts[0].conflict_type == ConflictType.UNDISCLOSED_VIOLATION
    assert conflicts[0].severity == ConflictSeverity.MEDIUM


def test_undisclosed_suspension_is_a_high_conflict():
    application = make_normalized_application("APP-1004")
    mvr, _, _ = records_for_app_1004()
    suspended = mvr.model_copy(
        update={
            "license_status": LicenseStatus.SUSPENDED,
            "suspension_type": SuspensionType.ADMINISTRATIVE,
        }
    )

    conflicts = conflicts_for(application, mvr=suspended)

    assert conflicts[0].conflict_type == ConflictType.UNDISCLOSED_SUSPENSION
    assert conflicts[0].severity == ConflictSeverity.HIGH


def test_undisclosed_dui_is_a_high_conflict():
    application = make_normalized_application("APP-1010")
    application.disclosures.dui_ever = False
    mvr = make_source_store().find_mvr("MH551908", "OH")

    conflicts = conflicts_for(application, mvr=mvr)

    types = []
    for conflict in conflicts:
        types.append(conflict.conflict_type)
    assert ConflictType.UNDISCLOSED_DUI in types


def test_disclosed_dui_and_suspension_give_no_conflict():
    application = make_normalized_application("APP-1010")
    mvr = make_source_store().find_mvr("MH551908", "OH")

    conflicts = conflicts_for(application, mvr=mvr)

    assert conflicts == []


def test_registry_zip_different_from_garaging_zip_is_a_high_conflict():
    application = make_normalized_application("APP-1013")
    vehicle = make_source_store().find_vehicle(application.vehicle.vin)

    conflicts = conflicts_for(application, vehicle=vehicle)

    assert conflicts[0].conflict_type == ConflictType.GARAGING_ZIP_MISMATCH
    assert conflicts[0].severity == ConflictSeverity.HIGH


def test_wrong_model_year_is_a_medium_vehicle_conflict():
    application = make_normalized_application("APP-1004")
    application.vehicle.year = 2018
    _, _, vehicle = records_for_app_1004()

    conflicts = conflicts_for(application, vehicle=vehicle)

    assert conflicts[0].conflict_type == ConflictType.VEHICLE_DESCRIPTION_MISMATCH
    assert conflicts[0].severity == ConflictSeverity.MEDIUM
    assert conflicts[0].evidence[1].field_path == "/model_year"


def test_same_name_ignores_case_and_punctuation():
    assert same_name("Cx 5", "CX-5")


def test_same_name_spots_a_different_model():
    assert not same_name("Civic", "ACCORD")


def _evidence_paths(conflicts):
    """Return the field paths every conflict cites, in order."""
    paths = []
    for conflict in conflicts:
        for ref in conflict.evidence:
            paths.append(ref.field_path)
    return paths


def test_no_disclosures_section_gives_no_disclosure_conflict():
    # Nothing was disclosed, so there is nothing to contradict.
    application = make_normalized_application("APP-1004")
    application.disclosures = None
    mvr, claims, vehicle = records_for_app_1004()

    conflicts = conflicts_for(application, mvr, claims, vehicle)

    assert conflicts == []


def test_stated_make_that_differs_from_the_vin_decode_is_cited():
    application = make_normalized_application("APP-1004")
    application.vehicle.make = "Toyota"
    _, _, vehicle = records_for_app_1004()

    conflicts = conflicts_for(application, vehicle=vehicle)

    assert _evidence_paths(conflicts) == ["/vehicle/make", "/make"]


def test_stated_model_that_differs_from_the_vin_decode_is_cited():
    application = make_normalized_application("APP-1004")
    application.vehicle.model = "Civic"
    _, _, vehicle = records_for_app_1004()

    conflicts = conflicts_for(application, vehicle=vehicle)

    assert _evidence_paths(conflicts) == ["/vehicle/model", "/model"]
