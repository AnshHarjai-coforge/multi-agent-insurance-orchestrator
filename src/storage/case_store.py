"""Skeleton: the SQLite case store arrives in the next commit."""

from pathlib import Path

from pydantic import JsonValue

from src.schemas.case import CaseRecord
from src.schemas.trace import CaseEvent


class CaseStore:
    """Skeleton."""

    def __init__(self, database_path: Path) -> None:
        """Skeleton."""
        self.database_path = database_path

    def create_case(self, record: CaseRecord) -> None:
        """Skeleton."""
        raise NotImplementedError

    def save_final_state(self, case_id: str, final_state: dict[str, JsonValue]) -> None:
        """Skeleton."""
        raise NotImplementedError

    def load_case(self, case_id: str) -> CaseRecord:
        """Skeleton."""
        raise NotImplementedError

    def append_event(self, event: CaseEvent) -> None:
        """Skeleton."""
        raise NotImplementedError

    def load_events(self, case_id: str) -> list[CaseEvent]:
        """Skeleton."""
        raise NotImplementedError

    def live_spend_usd(self) -> float:
        """Skeleton."""
        raise NotImplementedError
