"""The case record the graph carries from step to step (ADR-0001, PRD G.2)."""

from typing import Annotated, TypedDict

from pydantic import JsonValue


class StateOwnershipError(Exception):
    """A step tried to replace a slot that another write had already filled."""


def write_once(
    current: dict[str, JsonValue], new: dict[str, JsonValue]
) -> dict[str, JsonValue]:
    """Keep a slot's value, and refuse any write that would change it.

    LangGraph calls this only when the slot already holds a value: it stores the
    first value itself. Writing the same value again is harmless, so it is allowed.

    Raises:
        StateOwnershipError: the new value differs from the one already stored.
    """
    if new == current:
        return current
    raise StateOwnershipError("a filled case state slot cannot be given a new value")


class CaseState(TypedDict, total=False):
    """The case record: the submitted application and each agent's result.

    Every slot holds plain JSON data (a Pydantic model dumped with mode="json"),
    so each step re-validates what it reads. The case's identifiers are not here:
    no step reads them, and the cases table and the recorder already hold them.
    total=False, because each step returns only the slot it fills.
    """

    # Annotated[type, write_once] is how LangGraph is told which function merges
    # a step's write into the slot (a "reducer"). Ours refuses any change, so an
    # accidental overwrite is a loud error instead of a silent one.
    application_raw: Annotated[dict[str, JsonValue], write_once]
    intake: Annotated[dict[str, JsonValue], write_once]
    enrichment: Annotated[dict[str, JsonValue], write_once]
