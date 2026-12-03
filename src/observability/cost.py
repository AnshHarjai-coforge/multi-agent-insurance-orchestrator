"""Skeleton: the cost of one LLM call arrives in a later commit."""

from src.config import Settings


def call_cost_usd(
    settings: Settings, deployment: str, input_tokens: int, output_tokens: int
) -> float:
    """Skeleton."""
    raise NotImplementedError
