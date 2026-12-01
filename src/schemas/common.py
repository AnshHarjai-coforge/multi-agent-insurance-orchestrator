"""Shapes shared by more than one agent: agent names, issues and rejected LLM items."""

from enum import StrEnum

from pydantic import BaseModel, JsonValue

from src.schemas.evidence import EvidenceRef


class AgentName(StrEnum):
    """The four agents. The values are also the keys used in the case record."""

    INTAKE = "intake"
    ENRICHMENT = "enrichment"
    RISK_SCORING = "risk_scoring"
    RECOMMENDATION = "recommendation"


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


class RejectedLlmItem(BaseModel):
    """Something the LLM proposed that the checks afterwards refused, and why."""

    # What sort of item it was, for example "interpreted_fact" or "factor_commentary".
    item_kind: str
    # The item as the LLM wrote it, kept for audit.
    content: JsonValue
    reason: str
