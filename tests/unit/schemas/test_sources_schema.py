import pytest
from pydantic import ValidationError

from src.schemas.sources import (
    ClaimsRecord,
    FaultCode,
    MvrRecord,
    SuspensionType,
    TerritoryRecord,
)

pytestmark = pytest.mark.unit


def suspended_mvr_payload() -> dict:
    """Return an MVR payload for a license suspended after a DUI."""
    return {
        "record_id": "MVR-OH-TS551908",
        "report_date": "2026-11-02",
        "license_number": "TS551908",
        "license_state": "OH",
        "full_name": "SAMPLE, TEST",
        "date_of_birth": "1992-07-19",
        "license_class": "D",
        "license_status": "SUSPENDED",
        "license_expiration_date": "2028-07-19",
        "suspension_type": "DRIVING",
        "suspension_reason": "DUI conviction",
        "violations": [
            {
                "violation_date": "2025-01-10",
                "conviction_date": "2025-02-21",
                "acd_code": "A21",
                "description": "DUI - ALCOHOL",
                "state_points": 6,
            }
        ],
    }


def claims_payload(fault: str) -> dict:
    """Return a claims history payload with one collision claim."""
    return {
        "record_id": "CLM-90001",
        "report_date": "2026-11-02",
        "license_number": "TS551908",
        "date_of_birth": "1992-07-19",
        "full_name": "SAMPLE, TEST",
        "claims": [
            {
                "claim_number": "C-0001",
                "date_of_loss": "2025-09-14",
                "claim_type": "CO",
                "fault": fault,
                "amount_paid": 6840,
                "status": "C",
                "subject_role": "VEHICLE_OPERATOR",
                "vin": None,
            }
        ],
    }


def test_mvr_record_with_driving_suspension_validates():
    payload = suspended_mvr_payload()

    record = MvrRecord.model_validate(payload)

    assert record.suspension_type == SuspensionType.DRIVING


def test_mvr_record_rejects_unknown_license_status():
    payload = suspended_mvr_payload()
    payload["license_status"] = "PAUSED"

    with pytest.raises(ValidationError):
        MvrRecord.model_validate(payload)


def test_mvr_record_rejects_impossible_violation_date():
    payload = suspended_mvr_payload()
    payload["violations"][0]["violation_date"] = "2025-02-31"

    with pytest.raises(ValidationError):
        MvrRecord.model_validate(payload)


def test_claims_record_reads_fault_code():
    payload = claims_payload("AF")

    record = ClaimsRecord.model_validate(payload)

    assert record.claims[0].fault == FaultCode.AT_FAULT


def test_claims_record_rejects_yes_no_fault():
    payload = claims_payload("YES")

    with pytest.raises(ValidationError):
        ClaimsRecord.model_validate(payload)


def test_territory_record_rejects_unknown_tier():
    payload = {
        "record_id": "TER-43215",
        "zip": "43215",
        "state": "OH",
        "territory_code": "OH-012",
        "relativity": 1.12,
        "risk_tier": "EXTREME",
    }

    with pytest.raises(ValidationError):
        TerritoryRecord.model_validate(payload)
