"""The one place that builds the real parts of a run from Settings (PRD P.3)."""

from dataclasses import dataclass
from datetime import UTC, datetime

from langsmith import Client

from src.config import Settings
from src.evidence.source_store import SourceStore
from src.llm.client import LLMClient, make_foundry_client
from src.llm.fake import FakeLLMClient, load_offline_answers
from src.rules.policy import UnderwritingPolicy, load_policy
from src.storage.case_store import CaseStore


# @dataclass writes the __init__ that keeps each field below; it is a plain
# holder, so the scripts pass one value instead of three.
@dataclass
class Components:
    """The parts every case run shares: the case store, the records and the policy."""

    store: CaseStore
    sources: SourceStore
    policy: UnderwritingPolicy
    # None when LangSmith is off.
    langsmith: Client | None


def build_components(settings: Settings) -> Components:
    """Open the case store and load the records and the policy named in Settings.

    Raises:
        PolicyError: the policy file has a problem.
    """
    return Components(
        CaseStore(settings.database_path),
        SourceStore(settings.synthetic_data_dir / "sources"),
        load_policy(settings.policy_path),
        None,
    )


def build_llm(settings: Settings, scenario_id: str | None) -> LLMClient:
    """Return the LLM client settings.llm_mode asks for.

    "fake" answers with the scenario's offline answers, at no cost; "foundry"
    calls Claude on Microsoft Foundry.

    Raises:
        ValueError: fake mode without a scenario (only scenarios have offline
            answers), or a setting needed to reach Foundry is missing.
        FileNotFoundError: the scenario has no offline answers file.
    """
    if settings.llm_mode == "fake":
        if scenario_id is None:
            raise ValueError("fake mode needs a scenario; its offline answers are used")
        return FakeLLMClient(
            load_offline_answers(settings.synthetic_data_dir, scenario_id)
        )
    return make_foundry_client(
        settings.auth_mode,
        settings.anthropic_foundry_resource,
        settings.anthropic_foundry_api_key,
        settings.llm_timeout_seconds,
        settings.llm_max_tokens,
    )


def utc_now() -> datetime:
    """Return the current time in UTC: the clock real runs pass to the service."""
    return datetime.now(UTC)
