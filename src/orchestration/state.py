"""Skeleton: the case state and its write-once rule arrive in the next commit."""

from typing import TypedDict

from pydantic import JsonValue


class StateOwnershipError(Exception):
    """Skeleton."""


class CaseState(TypedDict, total=False):
    """Skeleton."""

    application_raw: dict[str, JsonValue]
    intake: dict[str, JsonValue]
    enrichment: dict[str, JsonValue]


def write_once(
    current: dict[str, JsonValue], new: dict[str, JsonValue]
) -> dict[str, JsonValue]:
    """Skeleton."""
    raise NotImplementedError
