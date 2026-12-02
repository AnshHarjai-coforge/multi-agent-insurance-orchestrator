from datetime import date

from tests.helpers import make_source_store


def test_find_mvr_returns_the_record_for_license_and_state():
    store = make_source_store()

    record = store.find_mvr("RE447192", "OH")

    assert record is not None
    assert record.record_id == "MVR-OH-RE447192"


def test_find_mvr_ignores_the_same_number_in_another_state():
    store = make_source_store()

    record = store.find_mvr("D08812457", "AZ")

    assert record is None


def test_find_claims_needs_the_date_of_birth_to_match():
    store = make_source_store()

    record = store.find_claims("RE447192", date(1985, 11, 30))

    assert record is not None
    assert record.record_id == "CLM-77420"


def test_find_claims_returns_none_for_unknown_driver():
    store = make_source_store()

    record = store.find_claims("RE447192", date(2000, 1, 1))

    assert record is None


def test_find_vehicle_returns_the_record_for_the_vin():
    store = make_source_store()

    record = store.find_vehicle("1HGCV1F37LA012345")

    assert record is not None
    assert record.make == "HONDA"


def test_find_territory_returns_the_record_for_the_zip():
    store = make_source_store()

    record = store.find_territory("44105")

    assert record is not None
    assert record.record_id == "TER-44105"


def test_has_record_knows_every_source():
    store = make_source_store()

    assert store.has_record("MVR-KY-D08812457")
    assert store.has_record("CLM-60318")
    assert store.has_record("TER-43215")


def test_has_record_is_false_for_an_unknown_id():
    store = make_source_store()

    assert not store.has_record("CLM-00000")
