"""Evidence references: pointers from a claim to the field that supports it (H.1)."""

from enum import StrEnum

from pydantic import BaseModel, JsonValue

from src.schemas.sources import SourceType


class RefStatus(StrEnum):
    """The result of checking one evidence reference."""

    VALID = "VALID"
    # The source ID exists nowhere.
    UNKNOWN_SOURCE = "UNKNOWN_SOURCE"
    # The record exists, but it belongs to someone else, not this case.
    NOT_LINKED_TO_CASE = "NOT_LINKED_TO_CASE"
    # The reference names a different application.
    FOREIGN_APPLICATION = "FOREIGN_APPLICATION"
    # The field path does not exist in the record.
    UNKNOWN_FIELD = "UNKNOWN_FIELD"
    # The field exists but holds a different value from the one claimed.
    VALUE_MISMATCH = "VALUE_MISMATCH"
    # The quoted text is not in the field.
    QUOTE_NOT_FOUND = "QUOTE_NOT_FOUND"


class EvidenceStatus(StrEnum):
    """How well a claim is supported, once all its references are checked."""

    VERIFIED = "VERIFIED"
    PARTIALLY_VERIFIED = "PARTIALLY_VERIFIED"
    UNVERIFIED = "UNVERIFIED"
    # An honest "nothing to cite", for example after the MVR lookup found no record.
    NO_EVIDENCE_AVAILABLE = "NO_EVIDENCE_AVAILABLE"


class EvidenceRef(BaseModel):
    """Points at one field of one source record that supports a claim."""

    # The application ID (for example "APP-1004") or a source record ID
    # (for example "CLM-88213").
    source_id: str
    # A JSON Pointer (RFC 6901), for example "/claims/0/fault".
    field_path: str
    # Required when citing free text, and it must be verbatim.
    quote: str | None = None


class VerifiedEvidence(BaseModel):
    """An evidence reference after checking, with the value actually found there."""

    ref: EvidenceRef
    # None when the source could not be found at all.
    source_type: SourceType | None
    status: RefStatus
    # Always read from the source itself, never taken from the model's answer.
    resolved_value: JsonValue


class EvidenceReport(BaseModel):
    """Every evidence reference an agent checked, valid or not."""

    checked: list[VerifiedEvidence]
