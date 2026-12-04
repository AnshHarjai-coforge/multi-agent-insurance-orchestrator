from src.rules.enrichment_rules import run_enrichment_rules
from src.schemas.common import IssueSeverity
from src.schemas.enrichment import LookupStatus
from src.schemas.sources import SourceType
from tests.helpers import (
    find_fact,
    make_normalized_application,
    make_policy,
    make_source_store,
)


def enrich(application_id):
    """Run the Python half of Enrichment on one synthetic application."""
    application = make_normalized_application(application_id)
    return run_enrichment_rules(application, make_source_store(), make_policy())


def test_each_source_is_looked_up_by_its_own_key():
    result = enrich("APP-1004")

    keys = {}
    for lookup in result.lookups:
        keys[lookup.source_type] = lookup.lookup_key
    assert keys[SourceType.MVR] == {"license_number": "RE447192", "license_state": "OH"}
    assert keys[SourceType.CLAIMS] == {
        "license_number": "RE447192",
        "date_of_birth": "1991-06-03",
    }
    assert keys[SourceType.VEHICLE] == {"vin": "1HGCV1F37LA012345"}
    assert keys[SourceType.TERRITORY] == {"zip": "43215"}


def test_found_records_are_copied_into_the_case():
    result = enrich("APP-1004")

    assert sorted(result.source_snapshots) == [
        "CLM-88213",
        "MVR-OH-RE447192",
        "TER-43215",
        "VEH-1HGCV1F37LA012345",
    ]


def test_record_fact_ids_start_at_r_001():
    result = enrich("APP-1004")

    assert result.record_facts[0].fact_id == "R-001"


def test_required_source_with_no_record_is_a_high_gap():
    result = enrich("APP-1005")

    assert result.lookups[0].status == LookupStatus.NO_HIT
    assert result.data_gaps[0].source_type == SourceType.MVR
    assert result.data_gaps[0].severity == IssueSeverity.HIGH
    assert "no record found" in result.data_gaps[0].reason


def test_lookup_without_its_identifiers_is_not_run_and_explained():
    result = enrich("APP-1003")

    looked_up = []
    for lookup in result.lookups:
        looked_up.append(lookup.source_type)
    assert SourceType.MVR not in looked_up
    assert result.data_gaps[0].reason == (
        "not looked up: needs the license number and state"
    )


def test_missing_vehicle_record_is_a_medium_gap():
    application = make_normalized_application("APP-1004")
    application.vehicle.vin = "1HGCV1F37LA099999"

    result = run_enrichment_rules(application, make_source_store(), make_policy())

    assert result.data_gaps[0].source_type == SourceType.VEHICLE
    assert result.data_gaps[0].severity == IssueSeverity.MEDIUM


def test_registry_zip_territory_is_the_one_scored():
    result = enrich("APP-1013")

    fact = find_fact(result.record_facts, "territory_risk_tier")
    assert fact.value == "HIGH"
    assert fact.evidence[0].source_id == "TER-44105"


def test_both_territories_are_copied_when_the_zips_differ():
    result = enrich("APP-1013")

    assert "TER-43017" in result.source_snapshots
    assert "TER-44105" in result.source_snapshots


def test_conflicts_are_part_of_the_result():
    result = enrich("APP-1004")

    assert result.conflicts[0].conflict_id == "CF-01"


def enrich_app_1013_registered_in(zip_code):
    """Run APP-1013 with its car registered in another ZIP code."""
    store = make_source_store()
    application = make_normalized_application("APP-1013")
    for vehicle in store.vehicle_records:
        if vehicle.vin == application.vehicle.vin:
            vehicle.registered_zip = zip_code
    return run_enrichment_rules(application, store, make_policy())


def test_registry_zip_without_a_territory_is_not_replaced_by_the_stated_zip():
    result = enrich_app_1013_registered_in("99999")

    names = []
    for fact in result.record_facts:
        names.append(fact.name)
    assert "territory_risk_tier" not in names


def test_registry_zip_without_a_territory_is_a_data_gap():
    result = enrich_app_1013_registered_in("99999")

    assert result.data_gaps[0].source_type == SourceType.TERRITORY
    assert result.data_gaps[0].reason == "no record found for {'zip': '99999'}"


def test_no_vin_means_no_vehicle_record():
    application = make_normalized_application("APP-1004")
    application.vehicle.vin = None

    result = run_enrichment_rules(application, make_source_store(), make_policy())

    assert "VEH-1HGCV1F37LA012345" not in result.source_snapshots


def test_no_garaging_zip_and_no_vin_means_no_territory_record():
    # Without a VIN there is no registry ZIP to look up instead.
    application = make_normalized_application("APP-1004")
    application.vehicle.garaging_zip = None
    application.vehicle.vin = None

    result = run_enrichment_rules(application, make_source_store(), make_policy())

    assert "TER-43215" not in result.source_snapshots
