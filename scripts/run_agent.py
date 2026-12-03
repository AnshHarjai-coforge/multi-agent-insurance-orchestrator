"""Run one agent on one scenario and print what it produced (lab Part 2 demo).

Usage: uv run python scripts/run_agent.py --agent intake --scenario SCN-01 [--llm fake]
--llm fake replays data/synthetic/offline_llm_responses/ at no cost; --llm foundry
calls Claude and costs money. The default comes from LLM_MODE. The agents before
the chosen one always run on their offline answers, so only the chosen agent can
call Claude.
"""

import argparse
import sys
from typing import NoReturn

from pydantic import BaseModel, JsonValue

from src.agents.enrichment import enrichment_agent
from src.agents.intake import intake_agent
from src.agents.recommendation import recommendation_agent
from src.agents.risk_scoring import risk_scoring_agent
from src.config import Settings, deployment_for, load_settings
from src.evidence.dataset import load_scenario_application
from src.evidence.source_store import SourceStore
from src.llm.client import LLMClient, make_foundry_client
from src.llm.errors import NonRetryableError, RetryableError
from src.llm.fake import FakeLLMClient, load_offline_answers
from src.llm.recording import RecordingLLMClient
from src.rules.policy import load_policy

AGENTS = ["intake", "enrichment", "risk_scoring", "recommendation"]


def fail(message: str) -> NoReturn:
    """Print a message for the person running the script and stop with exit code 1."""
    print(message)
    sys.exit(1)


def parse_args(default_llm: str) -> argparse.Namespace:
    """Read the command-line flags; the default LLM mode comes from Settings."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--agent", required=True, choices=AGENTS)
    parser.add_argument("--scenario", required=True, help="for example SCN-01")
    parser.add_argument("--llm", choices=["fake", "foundry"], default=default_llm)
    return parser.parse_args()


def agent_deployments(settings: Settings) -> dict[str, str]:
    """Return each agent's primary Foundry deployment, read from Settings.

    Raises:
        ValueError: a MODEL_<AGENT> setting is neither sonnet nor opus.
    """
    return {
        "intake": deployment_for(settings, settings.model_intake),
        "enrichment": deployment_for(settings, settings.model_enrichment),
        "risk_scoring": deployment_for(settings, settings.model_risk_scoring),
        "recommendation": deployment_for(settings, settings.model_recommendation),
    }


def load_offline(settings: Settings, scenario_id: str, needed: bool) -> FakeLLMClient:
    """Return a fake client with the scenario's offline answers, if any are needed.

    They are needed in fake mode, and for any agent after intake, because the
    agents before it run offline. Intake on Foundry needs none, so the file is not
    read and a missing file does not matter.
    """
    if not needed:
        return FakeLLMClient({})
    try:
        answers = load_offline_answers(settings.synthetic_data_dir, scenario_id)
    except FileNotFoundError:
        fail(f"no offline answers for {scenario_id} in offline_llm_responses/")
    return FakeLLMClient(answers)


def make_llm(settings: Settings, llm_mode: str, offline: FakeLLMClient) -> LLMClient:
    """Return the offline client for fake mode, or build the real one.

    Raises:
        ValueError: a setting needed to reach Foundry is missing.
    """
    if llm_mode == "fake":
        return offline
    return make_foundry_client(
        settings.auth_mode,
        settings.anthropic_foundry_resource,
        settings.anthropic_foundry_api_key,
        settings.llm_timeout_seconds,
        settings.llm_max_tokens,
    )


def client_for(
    agent: str, chosen: str, llm: LLMClient, offline: FakeLLMClient
) -> LLMClient:
    """Return llm for the chosen agent and the offline client for the ones before it."""
    if agent == chosen:
        return llm
    return offline


def run_chosen_agent(
    chosen: str,
    raw_application: dict[str, JsonValue],
    settings: Settings,
    deployments: dict[str, str],
    offline: FakeLLMClient,
    llm: LLMClient,
) -> BaseModel:
    """Run the agents in order up to the chosen one, and return its result.

    Only the chosen agent uses llm; the ones before it run on offline answers.
    """
    policy = load_policy(settings.policy_path)
    intake = intake_agent(
        raw_application,
        policy,
        client_for("intake", chosen, llm, offline),
        deployments["intake"],
        settings.effort_intake,
    )
    if chosen == "intake":
        return intake
    if intake.application is None:
        fail(f"{chosen} cannot run: intake found the application unprocessable")
    sources = SourceStore(settings.synthetic_data_dir / "sources")
    enrichment = enrichment_agent(
        raw_application,
        intake,
        sources,
        policy,
        client_for("enrichment", chosen, llm, offline),
        deployments["enrichment"],
        settings.effort_enrichment,
    )
    if chosen == "enrichment":
        return enrichment
    risk = risk_scoring_agent(
        raw_application,
        intake,
        enrichment,
        sources,
        policy,
        client_for("risk_scoring", chosen, llm, offline),
        deployments["risk_scoring"],
        settings.effort_risk_scoring,
    )
    if chosen == "risk_scoring":
        return risk
    return recommendation_agent(
        raw_application,
        intake,
        enrichment,
        risk,
        sources,
        policy,
        llm,
        deployments["recommendation"],
        settings.effort_recommendation,
    )


def print_calls(llm: RecordingLLMClient) -> None:
    """Print the deployment, tokens and duration of each LLM call that was made."""
    if not llm.calls:
        print("LLM calls: none")
        return
    for call in llm.calls:
        print(
            f"LLM call: deployment={call.deployment} "
            f"input_tokens={call.input_tokens} output_tokens={call.output_tokens} "
            f"duration_ms={call.duration_ms} stop_reason={call.stop_reason}"
        )


def main() -> None:
    """Run the chosen agent, print its result and its LLM calls."""
    settings = load_settings()
    args = parse_args(settings.llm_mode)
    try:
        raw_application = load_scenario_application(
            settings.synthetic_data_dir, args.scenario
        )
    except ValueError:
        fail(f"unknown scenario {args.scenario}; see data/synthetic/scenarios.json")
    needs_offline = args.llm == "fake" or args.agent != "intake"
    offline = load_offline(settings, args.scenario, needs_offline)
    try:
        deployments = agent_deployments(settings)
        llm = RecordingLLMClient(make_llm(settings, args.llm, offline))
    except ValueError as error:
        fail(f"settings problem: {error}")
    try:
        result = run_chosen_agent(
            args.agent, raw_application, settings, deployments, offline, llm
        )
    except (RetryableError, NonRetryableError) as error:
        fail(
            f"LLM call failed: {error.error_type}: {error} "
            f"(input_tokens={error.input_tokens}, output_tokens={error.output_tokens})"
        )
    print(result.model_dump_json(indent=2))
    print_calls(llm)


if __name__ == "__main__":
    main()
