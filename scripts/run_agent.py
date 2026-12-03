"""Run one agent on one scenario and print what it produced (lab Part 2 demo).

Usage: uv run python scripts/run_agent.py --agent intake --scenario SCN-01 [--llm fake]
--llm fake replays data/synthetic/offline_llm_responses/ at no cost; --llm foundry
calls Claude and costs money. The default comes from LLM_MODE.
"""

import argparse
import sys

from src.agents.intake import intake_agent
from src.config import Settings, deployment_for, load_settings
from src.evidence.dataset import load_scenario_application
from src.llm.client import LLMClient, make_foundry_client
from src.llm.errors import NonRetryableError, RetryableError
from src.llm.fake import FakeLLMClient, load_offline_answers
from src.llm.recording import RecordingLLMClient
from src.rules.policy import load_policy

# Grows by one name with each Phase 4 agent.
AGENTS = ["intake"]


def parse_args(default_llm: str) -> argparse.Namespace:
    """Read the command-line flags; the default LLM mode comes from Settings."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--agent", required=True, choices=AGENTS)
    parser.add_argument("--scenario", required=True, help="for example SCN-01")
    parser.add_argument("--llm", choices=["fake", "foundry"], default=default_llm)
    return parser.parse_args()


def make_llm(settings: Settings, llm_mode: str, scenario_id: str) -> LLMClient:
    """Build the fake client with the scenario's offline answers, or the real one."""
    if llm_mode == "fake":
        answers = load_offline_answers(settings.synthetic_data_dir, scenario_id)
        return FakeLLMClient(answers)
    return make_foundry_client(
        settings.auth_mode,
        settings.anthropic_foundry_resource,
        settings.anthropic_foundry_api_key,
        settings.llm_timeout_seconds,
        settings.llm_max_tokens,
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
    raw_application = load_scenario_application(
        settings.synthetic_data_dir, args.scenario
    )
    policy = load_policy(settings.policy_path)
    llm = RecordingLLMClient(make_llm(settings, args.llm, args.scenario))
    deployment = deployment_for(settings, settings.model_intake)
    try:
        result = intake_agent(
            raw_application, policy, llm, deployment, settings.effort_intake
        )
    except (RetryableError, NonRetryableError) as error:
        print(
            f"LLM call failed: {error.error_type}: {error} "
            f"(input_tokens={error.input_tokens}, output_tokens={error.output_tokens})"
        )
        sys.exit(1)
    print(result.model_dump_json(indent=2))
    print_calls(llm)


if __name__ == "__main__":
    main()
