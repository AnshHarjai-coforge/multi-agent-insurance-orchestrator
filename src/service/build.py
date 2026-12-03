"""Skeleton: the wiring arrives in a later commit."""

from dataclasses import dataclass
from datetime import datetime

from src.config import Settings
from src.evidence.source_store import SourceStore
from src.llm.client import LLMClient
from src.rules.policy import UnderwritingPolicy
from src.storage.case_store import CaseStore


@dataclass
class Components:
    """Skeleton."""

    store: CaseStore
    sources: SourceStore
    policy: UnderwritingPolicy


def build_components(settings: Settings) -> Components:
    """Skeleton."""
    raise NotImplementedError


def build_llm(settings: Settings, scenario_id: str | None) -> LLMClient:
    """Skeleton."""
    raise NotImplementedError


def utc_now() -> datetime:
    """Skeleton."""
    raise NotImplementedError
