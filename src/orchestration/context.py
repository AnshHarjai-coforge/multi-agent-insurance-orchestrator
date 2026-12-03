"""The tools one graph run uses, handed to every node and never kept in the state."""

from dataclasses import dataclass

from src.config import Settings
from src.evidence.source_store import SourceStore
from src.llm.client import LLMClient
from src.observability.recorder import TraceRecorder
from src.rules.policy import UnderwritingPolicy


# @dataclass writes the __init__ that keeps each field below. It is here because
# LangGraph accepts only a dataclass, a TypedDict or a Pydantic model as the
# context type.
@dataclass
class RunContext:
    """What the nodes of one case's run need besides the case state (PRD G.1).

    A new one is made for every case, so cases never share a recorder or an LLM
    client's call count. It is LangGraph's context_schema: LangGraph hands it to
    each node as runtime.context and never saves it, unlike the state.
    """

    llm: LLMClient
    sources: SourceStore
    policy: UnderwritingPolicy
    recorder: TraceRecorder
    settings: Settings
