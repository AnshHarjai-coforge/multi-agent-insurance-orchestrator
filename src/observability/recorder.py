"""Skeleton: the trace recorder arrives in the next commit."""

from collections.abc import Callable
from datetime import datetime
from typing import Any

from pydantic import JsonValue

from src.config import Settings
from src.llm.client import LLMResult
from src.schemas.common import AgentName
from src.storage.case_store import CaseStore


class TraceRecorder:
    """Skeleton."""

    def __init__(
        self,
        store: CaseStore,
        case_id: str,
        settings: Settings,
        clock: Callable[[], datetime],
    ) -> None:
        """Skeleton."""
        self.store = store

    def case_submitted(self) -> None:
        """Skeleton."""
        raise NotImplementedError

    def attempt_started(
        self, agent: AgentName, attempt: int, received: dict[str, JsonValue]
    ) -> None:
        """Skeleton."""
        raise NotImplementedError

    def attempt_succeeded(
        self,
        agent: AgentName,
        attempt: int,
        produced: dict[str, JsonValue],
        call: LLMResult[Any] | None,
    ) -> None:
        """Skeleton."""
        raise NotImplementedError

    def attempt_failed(
        self, agent: AgentName, attempt: int, deployment: str, error: Exception
    ) -> None:
        """Skeleton."""
        raise NotImplementedError
