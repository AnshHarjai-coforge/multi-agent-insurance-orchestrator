"""Shapes shared by more than one agent: agent names, facts and issues."""

from enum import StrEnum

from pydantic import BaseModel, JsonValue

from src.schemas.evidence import EvidenceRef, EvidenceStatus


class AgentName(StrEnum):
    """The four agents. The values are also the keys used in the case record."""

    INTAKE = "intake"
    ENRICHMENT = "enrichment"
    RISK_SCORING = "risk_scoring"
    RECOMMENDATION = "recommendation"


class Fact(BaseModel):
    """One fact about the case, with the evidence behind it.

    Intake makes facts from the application (IDs "F-001", "F-002", ...) and
    Enrichment makes them from the source records (IDs "R-001", ...).
    """

    # A stable ID, so later agents can cite the fact.
    fact_id: str
    # For example "driver_age" or "at_fault_accidents".
    name: str
    value: JsonValue
    evidence: list[EvidenceRef]
    evidence_status: EvidenceStatus


class IssueType(StrEnum):
    """The kind of problem an issue describes."""

    MISSING = "MISSING"
    INVALID_FORMAT = "INVALID_FORMAT"
    AMBIGUOUS = "AMBIGUOUS"
    INCONSISTENT = "INCONSISTENT"
    SUSPICIOUS_CONTENT = "SUSPICIOUS_CONTENT"
    CONFLICT = "CONFLICT"
    DATA_GAP = "DATA_GAP"


class IssueSeverity(StrEnum):
    """How much an issue matters to the decision."""

    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class Issue(BaseModel):
    """A business problem found in a case. Problems are data, never exceptions."""

    issue_id: str
    # The agent that raised it, so the case record shows where each issue came from.
    agent: AgentName
    issue_type: IssueType
    severity: IssueSeverity
    # A JSON Pointer into the application, when the issue is about one field.
    field_path: str | None
    message: str
    evidence: list[EvidenceRef]
