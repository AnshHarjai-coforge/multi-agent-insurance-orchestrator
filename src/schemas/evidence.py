"""Evidence: pointers from a claim to the field that supports it (PRD H.1).

Only the two basic shapes live here for now. The evidence checker, and the shapes
for its results, are built in Phase 2.
"""

from enum import StrEnum

from pydantic import BaseModel


class EvidenceStatus(StrEnum):
    """How well a claim is supported, once its pointers are checked."""

    VERIFIED = "VERIFIED"
    PARTIALLY_VERIFIED = "PARTIALLY_VERIFIED"
    UNVERIFIED = "UNVERIFIED"
    # An honest "nothing to cite", for example after the MVR lookup found no record.
    NO_EVIDENCE_AVAILABLE = "NO_EVIDENCE_AVAILABLE"


class EvidenceRef(BaseModel):
    """Points at one field of one record that supports a claim."""

    # The application ID (for example "APP-1004") or a source record ID
    # (for example "CLM-88213").
    source_id: str
    # A JSON Pointer (RFC 6901): the path to the field inside that record.
    # "/claims/0/fault" means: the "claims" list, its first entry, the "fault" field.
    field_path: str
    # Required when citing free text, and it must be word for word.
    quote: str | None = None
