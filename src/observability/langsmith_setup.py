"""Skeleton: the LangSmith setup arrives in a later commit."""

from typing import Any

from langsmith import Client

from src.config import Settings


def keep_shown_keys(data: dict[str, Any]) -> dict[str, Any]:
    """Skeleton."""
    raise NotImplementedError


def make_langsmith_client(settings: Settings) -> Client | None:
    """Skeleton."""
    raise NotImplementedError
