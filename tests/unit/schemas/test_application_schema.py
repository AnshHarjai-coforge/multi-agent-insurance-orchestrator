import pytest
from pydantic import ValidationError

from src.schemas.application import RawApplication
from tests.helpers import minimal_raw_application

pytestmark = pytest.mark.unit


def test_raw_application_accepts_minimal_payload():
    payload = minimal_raw_application()

    application = RawApplication.model_validate(payload)

    assert application.application_id == "APP-9001"
    assert application.applicant.date_of_birth is None


def test_raw_application_accepts_impossible_date_as_text():
    payload = minimal_raw_application()
    payload["applicant"] = {"date_of_birth": "1990-02-31"}

    application = RawApplication.model_validate(payload)

    assert application.applicant.date_of_birth == "1990-02-31"


def test_raw_application_accepts_negative_mileage():
    payload = minimal_raw_application()
    payload["vehicle"] = {"annual_mileage": -500}

    application = RawApplication.model_validate(payload)

    assert application.vehicle.annual_mileage == -500


def test_raw_application_rejects_text_for_mileage_with_field_path():
    payload = minimal_raw_application()
    payload["vehicle"] = {"annual_mileage": "lots"}

    with pytest.raises(ValidationError) as caught:
        RawApplication.model_validate(payload)

    assert caught.value.errors()[0]["loc"] == ("vehicle", "annual_mileage")


def test_raw_application_requires_application_id():
    payload = minimal_raw_application()
    del payload["application_id"]

    with pytest.raises(ValidationError):
        RawApplication.model_validate(payload)
