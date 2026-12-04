"""The one place that builds the real parts of a run from Settings (PRD P.3)."""

from dataclasses import dataclass
from datetime import UTC, datetime

from langsmith import Client

from src.config import Settings
from src.evidence.source_store import SourceStore
from src.llm.client import LLMClient, make_foundry_client
from src.llm.fake import FakeLLMClient, load_offline_answers
from src.observability.langsmith_setup import make_langsmith_client
from src.observability.logging_setup import setup_logging
from src.rules.policy import UnderwritingPolicy, load_policy
from src.schemas.scenario import FaultPlan
from src.storage.case_store import CaseStore


# @dataclass writes the __init__ that keeps each field below; it is a plain
# holder, so the scripts pass one value instead of four.
@dataclass
class Components:
    """The parts every case run shares: case store, records, policy and LangSmith."""

    store: CaseStore
    sources: SourceStore
    policy: UnderwritingPolicy
    # None when LangSmith is off.
    langsmith: Client | None


def build_components(settings: Settings) -> Components:
    """Open the case store, load the records and policy, and set up LangSmith.

    Raises:
        PolicyError: the policy file has a problem.
        ValueError: LangSmith tracing is on without an API key.
    """
    return Components(
        CaseStore(settings.database_path),
        SourceStore(settings.synthetic_data_dir / "sources"),
        load_policy(settings.policy_path),
        make_langsmith_client(settings),
    )


def choose_fault_plan(
    settings: Settings, scenario_id: str | None, fault_flag: str | None
) -> FaultPlan | None:
    """Return the fault plan for a case: the --fault flag's, or the scenario's."""
    raise NotImplementedError


def build_llm(
    settings: Settings, scenario_id: str | None, fault_plan: FaultPlan | None
) -> LLMClient:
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
    return make_foundry_client(settings)


def utc_now() -> datetime:
    """Return the current time in UTC: the clock real runs pass to the service."""
    return datetime.now(UTC)


def start_logging(settings: Settings) -> None:
    """Send log lines to the console and the log file named in Settings.

    Scripts call this instead of setup_logging, because they may not import
    src/observability/ (P.3).
    """
    setup_logging(settings.log_path, settings.log_level)
