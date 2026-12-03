"""Skeleton: the intake and enrichment nodes arrive in the next commit."""

from langgraph.runtime import Runtime

from src.orchestration.context import RunContext
from src.orchestration.state import CaseState


def intake_node(state: CaseState, runtime: Runtime[RunContext]) -> CaseState:
    """Skeleton."""
    raise NotImplementedError


def enrichment_node(state: CaseState, runtime: Runtime[RunContext]) -> CaseState:
    """Skeleton."""
    raise NotImplementedError


def route_after_intake(state: CaseState) -> str:
    """Skeleton."""
    raise NotImplementedError
