"""The tools one graph run uses, handed to every node and never kept in the state."""

from src.config import Settings
from src.evidence.source_store import SourceStore
from src.llm.client import LLMClient
from src.observability.recorder import TraceRecorder
from src.rules.policy import UnderwritingPolicy


class RunContext:
    """What the nodes of one case's run need besides the case state (PRD G.1).

    A new one is made for every case, so cases never share a recorder or an LLM
    client's call count. It is LangGraph's context_schema: LangGraph hands it to
    each node as runtime.context and never saves it, unlike the state.
    """

    def __init__(
        self,
        llm: LLMClient,
        sources: SourceStore,
        policy: UnderwritingPolicy,
        recorder: TraceRecorder,
        settings: Settings,
    ) -> None:
        """Keep the case's LLM client, records, policy, recorder and settings."""
        self.llm = llm
        self.sources = sources
        self.policy = policy
        self.recorder = recorder
        self.settings = settings
