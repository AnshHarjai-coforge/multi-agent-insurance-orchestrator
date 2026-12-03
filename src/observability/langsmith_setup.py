"""LangSmith, the optional trace viewer: what it may see, and its client (ADR-0004).

LangSmith never receives raw case data (Phase 5 decision). Every run's inputs and
outputs pass through keep_shown_keys, which keeps only an allowed list of keys.
The graph's steps carry case data under other keys (application_raw, intake,
enrichment ...), so they arrive empty; LangSmith still shows the tree of steps,
their timings, the case ID and the scenario. The model calls keep their prompt and
answer, which the privacy layer has already labelled (ADR-0006), and their tokens.
"""

from typing import Any

from langsmith import Client

from src.config import Settings

# The keys LangSmith may see. They are the traced model call's inputs and outputs
# (src/llm/client.py), none of which holds raw case data. A list of what is
# allowed, rather than of what is not, so a new state slot is hidden by default.
SHOWN_KEYS = [
    "agent",
    "deployment",
    "effort",
    "system",
    "user",
    "output",
    "usage_metadata",
    "stop_reason",
]


def keep_shown_keys(data: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of a run's inputs or outputs with only the allowed keys."""
    shown = {}
    for key in data:
        if key in SHOWN_KEYS:
            shown[key] = data[key]
    return shown


def make_langsmith_client(settings: Settings) -> Client | None:
    """Return a LangSmith client that hides case data, or None when tracing is off.

    Sending happens on a background thread: if LangSmith is down, it logs a
    warning and the case is unaffected.

    Raises:
        ValueError: tracing is on but LANGSMITH_API_KEY is not set.
    """
    if not settings.langsmith_tracing:
        return None
    if settings.langsmith_api_key is None:
        raise ValueError("LANGSMITH_TRACING is true but LANGSMITH_API_KEY is not set")
    return Client(
        api_url=settings.langsmith_endpoint,
        api_key=settings.langsmith_api_key.get_secret_value(),
        hide_inputs=keep_shown_keys,
        hide_outputs=keep_shown_keys,
    )
