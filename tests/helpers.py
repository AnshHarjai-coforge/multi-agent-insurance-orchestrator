"""Small, explicit builders for test data. Each returns a fresh object every call."""

from src.schemas.evidence import EvidenceRef


def minimal_raw_application() -> dict:
    """Return the smallest application payload that is structurally valid."""
    return {
        "application_id": "APP-9001",
        "submitted_at": "2026-11-02T14:05:00Z",
        "product": "personal_auto",
        "applicant": {},
        "vehicle": {},
    }


def make_evidence_ref() -> EvidenceRef:
    """Return an evidence reference to a claims record field."""
    return EvidenceRef(source_id="CLM-88213", field_path="/claims/0/fault")
