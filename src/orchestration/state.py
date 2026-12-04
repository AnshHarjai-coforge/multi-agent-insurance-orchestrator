"""The case record the graph carries from step to step (ADR-0001, PRD G.2)."""

from typing import Annotated, TypedDict

from pydantic import JsonValue


class StateOwnershipError(Exception):
    """A step tried to replace a slot that another write had already filled."""


def write_once(
    current: dict[str, JsonValue], new: dict[str, JsonValue]
) -> dict[str, JsonValue]:
    """Fill an empty slot, and refuse any later write that would change it.

    Writing the same value again is harmless, so it is allowed.

    Raises:
        StateOwnershipError: the new value differs from the one already stored.
    """
    # LangGraph starts every dict slot as an empty dict and calls this on the
    # first write too, so an empty slot means "not filled yet". No agent result
    # is ever an empty dict.
    if not current:
        return new
    if new == current:
        return current
    raise StateOwnershipError("a filled case state slot cannot be given a new value")


class CaseState(TypedDict, total=False):
    """The case record: the application, each agent's result, and how it ended.

    Each agent's slot is named after the agent (AgentName). escalation is filled
    only when the case goes to a human without a recommendation, and
    system_decision is filled last, on every finished case.

    Every slot holds plain JSON data (a Pydantic model dumped with mode="json"),
    so each step re-validates what it reads. The case's identifiers are not here:
    no step reads them, and the cases table and the recorder already hold them.
    LangGraph starts every slot as an empty dict, so an empty slot is one that no
    step has filled. total=False, because each step returns only its own slot.
    """

    # Annotated[type, write_once] is how LangGraph is told which function merges
    # a step's write into the slot (a "reducer"). Ours refuses any change, so an
    # accidental overwrite is a loud error instead of a silent one.
    application_raw: Annotated[dict[str, JsonValue], write_once]
    intake: Annotated[dict[str, JsonValue], write_once]
    enrichment: Annotated[dict[str, JsonValue], write_once]
    risk_scoring: Annotated[dict[str, JsonValue], write_once]
    recommendation: Annotated[dict[str, JsonValue], write_once]
    escalation: Annotated[dict[str, JsonValue], write_once]
    system_decision: Annotated[dict[str, JsonValue], write_once]
