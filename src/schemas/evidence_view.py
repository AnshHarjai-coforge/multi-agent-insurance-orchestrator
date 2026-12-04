"""The shapes the app shows evidence with: claim items and record lines (PRD H.4)."""

from pydantic import BaseModel

from src.schemas.evidence import EvidenceRef, EvidenceStatus


class ClaimItem(BaseModel):
    """One thing an agent claims, with the evidence pointers behind it.

    A fact, an issue, a conflict, a risk factor, a finding, a consideration, or
    the recommendation's citations.
    """

    # For example "F-010", "CF-01", "RF-01" or "FN-02".
    item_id: str
    # A short label: kind, severity, rule or points, e.g. "INCONSISTENT · MEDIUM".
    tag: str
    text: str
    # None for items Python made from records it looked up itself (conflicts,
    # factors), which need no evidence status.
    evidence_status: EvidenceStatus | None
    evidence: list[EvidenceRef]


class RecordLine(BaseModel):
    """One line of a record shown as indented JSON, and whether a pointer cites it."""

    text: str
    cited: bool
