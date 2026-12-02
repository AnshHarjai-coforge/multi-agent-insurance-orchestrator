"""What the Enrichment agent produces (PRD F.2).

Only the parts Python produces are here. The parts the LLM adds (findings, and
explanations of conflicts and data gaps) come in Phase 4.
"""

from enum import StrEnum

from pydantic import BaseModel, JsonValue

from src.schemas.common import Fact, IssueSeverity
from src.schemas.evidence import EvidenceRef
from src.schemas.sources import SourceType


class LookupStatus(StrEnum):
    """The result of one source lookup.

    A lookup that cannot run, because an identifier is missing, is not recorded as a
    lookup at all; a data gap explains why instead.
    """

    HIT = "HIT"
    NO_HIT = "NO_HIT"


class Lookup(BaseModel):
    """One lookup against an outside source, and what it found."""

    source_type: SourceType
    # The identifiers used, for example {"license_number": "...", "license_state": ...}.
    lookup_key: dict[str, str]
    status: LookupStatus
    # The record found; None unless the status is HIT.
    record_id: str | None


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
    # Only Python finds conflicts, from records it looked up itself, so a conflict
    # needs no evidence status; the LLM can neither add nor resolve one.
    evidence: list[EvidenceRef]


class DataGap(BaseModel):
    """A source we needed but could not get, for example an MVR with no record."""

    gap_id: str
    source_type: SourceType
    severity: IssueSeverity
    reason: str


class EnrichmentResult(BaseModel):
    """What Enrichment hands on: lookups, record copies, facts and problems."""

    lookups: list[Lookup]
    # A copy of each record as it was when the decision was made, keyed by record
    # ID, so the case can be audited later even if the source changes.
    source_snapshots: dict[str, JsonValue]
    record_facts: list[Fact]
    conflicts: list[Conflict]
    data_gaps: list[DataGap]
