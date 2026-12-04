"""What the app's Evidence and Full Trace tabs show (PRD H.4).

Each agent's claims with their evidence pointers, the value each pointer finds,
and the cited record as indented JSON lines with the cited ones marked.
Everything is read from a case's final state, which holds the application and a
copy of every record as it was at decision time.
"""

from pydantic import JsonValue

from src.schemas.common import AgentName
from src.schemas.evidence import EvidenceRef
from src.schemas.evidence_view import ClaimItem, RecordLine


def rule_items(agent: AgentName, slot: dict[str, JsonValue]) -> list[ClaimItem]:
    """Return the claims Python made in an agent's step, in the order it made them."""
    raise NotImplementedError


def model_items(agent: AgentName, slot: dict[str, JsonValue]) -> list[ClaimItem]:
    """Return the claims the model made in an agent's step that Python accepted."""
    raise NotImplementedError


def find_record(
    final_state: dict[str, JsonValue], source_id: str
) -> dict[str, JsonValue] | None:
    """Return the application or record a pointer names, or None if not in the case."""
    raise NotImplementedError


def cited_value(final_state: dict[str, JsonValue], ref: EvidenceRef) -> str:
    """Return the value a pointer finds, as short text."""
    raise NotImplementedError


def record_lines(record: JsonValue, pointer: str | None) -> list[RecordLine]:
    """Return a record as indented JSON lines, marking the lines the pointer cites."""
    raise NotImplementedError


def key_factor_chain(
    final_state: dict[str, JsonValue], item_id: str
) -> list[ClaimItem]:
    """Return a key factor and, for a risk factor, the facts it was scored from."""
    raise NotImplementedError


def rejected_items(final_state: dict[str, JsonValue]) -> list[str]:
    """Return every model item an agent rejected, each line naming the agent."""
    raise NotImplementedError
