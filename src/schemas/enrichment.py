"""What the Enrichment agent produces (PRD F.2), and what its LLM is asked to return.

EnrichmentInterpretation and its parts are the LLM's proposal. Python checks each
item before any of it reaches EnrichmentResult, the accepted output.
"""

from enum import StrEnum

from pydantic import BaseModel, JsonValue

from src.schemas.common import Fact, IssueSeverity
from src.schemas.evidence import EvidenceRef, EvidenceStatus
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


class FindingDirection(StrEnum):
    """Which way a finding moves the risk, in the LLM's reading."""

    INCREASES_RISK = "INCREASES_RISK"
    DECREASES_RISK = "DECREASES_RISK"
    NEUTRAL = "NEUTRAL"


class Materiality(StrEnum):
    """How much a finding should matter to an underwriter, in the LLM's reading."""

    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class ProposedFinding(BaseModel):
    """Something in the records the LLM thinks matters, with the fields that show it."""

    summary: str
    direction: FindingDirection
    materiality: Materiality
    # Pointers to the fields that support it; Python checks every one.
    evidence: list[EvidenceRef]


class ConflictNote(BaseModel):
    """The LLM's explanation of one conflict that Python found.

    There is no field to resolve a conflict or change its severity, so the LLM has
    no way to do either.
    """

    # Must be the ID of a conflict Python found, for example "CF-01".
    conflict_id: str
    possible_explanations: str
    what_to_verify: str


class GapNote(BaseModel):
    """The LLM's explanation of what one missing record leaves unknown."""

    # Must be the ID of a data gap Python found, for example "DG-01".
    gap_id: str
    impact: str


class EnrichmentInterpretation(BaseModel):
    """Everything the enrichment LLM returns from one read of the records."""

    findings: list[ProposedFinding]
    conflict_notes: list[ConflictNote]
    gap_notes: list[GapNote]


class Finding(BaseModel):
    """A finding from the LLM, after Python has checked its evidence.

    An unverified finding is kept and shown flagged. No finding feeds scoring,
    whatever its status; scoring reads only the record facts.
    """

    # A stable ID such as "FN-01", so later agents can cite the finding.
    finding_id: str
    summary: str
    direction: FindingDirection
    materiality: Materiality
    evidence: list[EvidenceRef]
    evidence_status: EvidenceStatus


class EnrichmentResult(BaseModel):
    """What Enrichment hands on: lookups, record copies, facts and problems.

    The last four fields come from the LLM step. They have defaults so that the
    Python half (run_enrichment_rules) can build a result before the LLM step runs;
    the agent always sets them. Pydantic copies a [] default for every new object,
    so results never share one list.
    """

    lookups: list[Lookup]
    # A copy of each record as it was when the decision was made, keyed by record
    # ID, so the case can be audited later even if the source changes.
    source_snapshots: dict[str, JsonValue]
    record_facts: list[Fact]
    conflicts: list[Conflict]
    data_gaps: list[DataGap]
    findings: list[Finding] = []
    conflict_notes: list[ConflictNote] = []
    gap_notes: list[GapNote] = []
    # One line per LLM item that failed a check, saying which item and why.
    rejected_llm_items: list[str] = []
