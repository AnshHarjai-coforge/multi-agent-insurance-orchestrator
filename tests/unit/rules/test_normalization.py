from datetime import date

from src.rules.normalization import (
    clean_code,
    clean_text,
    normalize_application,
    parse_date,
    whole_years_between,
)
from src.schemas.application import RawApplication
from tests.helpers import load_application_raw


def test_clean_text_trims_spaces():
    assert clean_text("  Camry ") == "Camry"


def test_clean_text_treats_blank_as_missing():
    assert clean_text("   ") is None


def test_clean_code_upper_cases_a_vin():
    assert clean_code(" 1hgcv1f37la012345") == "1HGCV1F37LA012345"


def test_parse_date_reads_iso_date():
    assert parse_date("1991-06-03") == date(1991, 6, 3)


def test_parse_date_rejects_impossible_date():
    assert parse_date("1990-02-31") is None


def test_whole_years_counts_age_before_birthday():
    years = whole_years_between(date(1991, 11, 3), date(2026, 11, 2))

    assert years == 34


def test_whole_years_counts_age_on_birthday():
    years = whole_years_between(date(1991, 11, 2), date(2026, 11, 2))

    assert years == 35


def test_normalize_application_derives_age_at_submission():
    raw = RawApplication.model_validate(load_application_raw("APP-1004"))

    application = normalize_application(raw, [])

    # Born 1991-06-03, submitted 2026-11-02.
    assert application.driver_age == 35
    assert application.years_licensed == 18


def test_normalize_application_drops_unusable_fields():
    raw = RawApplication.model_validate(load_application_raw("APP-1004"))

    application = normalize_application(raw, ["/vehicle/annual_mileage"])

    assert application.vehicle.annual_mileage is None
    assert application.vehicle.garaging_zip == "43215"


def test_normalize_application_has_no_age_without_date_of_birth():
    raw = RawApplication.model_validate(load_application_raw("APP-1004"))

    application = normalize_application(raw, ["/applicant/date_of_birth"])

    assert application.driver_age is None
