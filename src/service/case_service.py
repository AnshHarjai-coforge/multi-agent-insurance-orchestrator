"""Skeleton: the case service arrives in the next commit."""

from collections.abc import Callable
from datetime import datetime

from pydantic import JsonValue

from src.config import Settings
from src.llm.client import LLMClient
from src.schemas.case import CaseRecord
from src.schemas.trace import CaseEvent
from src.service.build import Components
from src.storage.case_store import CaseStore


class SpendingCapError(Exception):
    """Skeleton."""


def submit_case(
    application_raw: dict[str, JsonValue],
    scenario_id: str | None,
    llm: LLMClient,
    components: Components,
    settings: Settings,
    clock: Callable[[], datetime],
) -> CaseRecord:
    """Skeleton."""
    raise NotImplementedError


def get_case(store: CaseStore, case_id: str) -> CaseRecord:
    """Skeleton."""
    raise NotImplementedError


def get_case_events(store: CaseStore, case_id: str) -> list[CaseEvent]:
    """Skeleton."""
    raise NotImplementedError
