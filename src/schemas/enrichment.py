"""What the Enrichment agent produces (F.2)."""

from enum import StrEnum

from pydantic import BaseModel, JsonValue

from src.schemas.common import IssueSeverity
from src.schemas.evidence import EvidenceRef, EvidenceReport, EvidenceStatus
from src.schemas.sources import SourceType


class LookupStatus(StrEnum):
    """The result of one source lookup."""

    HIT = "HIT"
    NO_HIT = "NO_HIT"
    ERROR = "ERROR"


class Lookup(BaseModel):
    """One lookup against an outside source, and what it found."""

    source_type: SourceType
    # The identifiers used, for example {"license_number": "...", "license_state": ...}.
    lookup_key: dict[str, str]
    status: LookupStatus
    # The record found; None unless the status is HIT.
    record_id: str | None


class RecordFact(BaseModel):
    """A fact worked out from a source record, for example at_fault_accidents = 1."""

    # A stable ID such as "R-003", so later agents can cite it.
    fact_id: str
    name: str
    value: JsonValue
    evidence: list[EvidenceRef]
    evidence_status: EvidenceStatus


class ConflictType(StrEnum):
    """The disagreements between the application and the records we look for."""

    UNDISCLOSED_ACCIDENT = "UNDISCLOSED_ACCIDENT"
    UNDISCLOSED_VIOLATION = "UNDISCLOSED_VIOLATION"
    UNDISCLOSED_SUSPENSION = "UNDISCLOSED_SUSPENSION"
    UNDISCLOSED_DUI = "UNDISCLOSED_DUI"
    GARAGING_ZIP_MISMATCH = "GARAGING_ZIP_MISMATCH"
    VEHICLE_DESCRIPTION_MISMATCH = "VEHICLE_DESCRIPTION_MISMATCH"


class ConflictSeverity(StrEnum):
    """How serious a conflict is. Only HIGH forces a referral (gate G3)."""

    HIGH = "HIGH"
    MEDIUM = "MEDIUM"


class Conflict(BaseModel):
    """A disagreement between what the applicant said and what a record shows."""

    # A stable ID such as "CF-01".
    conflict_id: str
    conflict_type: ConflictType
    severity: ConflictSeverity
    description: str
    # Evidence from both sides: the application field and the record field.
    evidence: list[EvidenceRef]
    evidence_status: EvidenceStatus
    # The LLM's possible explanations; it can explain a conflict but never resolve it.
    llm_explanation: str | None
    # What a human underwriter should check, suggested by the LLM.
    what_to_verify: list[str]


class DataGap(BaseModel):
    """A source we needed but could not get, for example an MVR with no record."""

    gap_id: str
    source_type: SourceType
    severity: IssueSeverity
    reason: str
    # The LLM's view of what the gap means for the decision; None before the call.
    impact: str | None


class FindingDirection(StrEnum):
    """Which way a finding pushes the risk."""

    INCREASES = "INCREASES"
    DECREASES = "DECREASES"
    NEUTRAL = "NEUTRAL"
    CONFLICT = "CONFLICT"


class Materiality(StrEnum):
    """How much a finding matters."""

    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class Finding(BaseModel):
    """An LLM observation about the records, accepted only with checked evidence."""

    finding_id: str
    category: str
    summary: str
    direction: FindingDirection
    materiality: Materiality
    evidence: list[EvidenceRef]
    # A finding that is not VERIFIED is shown flagged and never feeds the score.
    evidence_status: EvidenceStatus


class EnrichmentResult(BaseModel):
    """Everything Enrichment hands on: lookups, record snapshots, facts and problems."""

    lookups: list[Lookup]
    # A copy of each record as it was when the decision was made, keyed by record
    # ID, so the case can be audited later even if the source changes.
    source_snapshots: dict[str, JsonValue]
    record_facts: list[RecordFact]
    conflicts: list[Conflict]
    data_gaps: list[DataGap]
    findings: list[Finding]
    evidence_report: EvidenceReport
