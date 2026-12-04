"""Rebuild the offline answers that --llm fake replays, from the latest live cases.

Usage: uv run python scripts/save_offline_answers.py --latest 25
For each scenario among the latest live cases, the model answers of its newest
case that reached the expected outcome and reason codes with nothing rejected
replace data/synthetic/offline_llm_responses/<scenario>.json. When no case did,
the file is kept and the newest case's problems are printed. Choose --latest so
it covers only runs on the current prompts. Makes no LLM call.
"""

import argparse
import sys
from typing import NoReturn

from src.config import load_settings
from src.rules.policy import PolicyError
from src.service.build import build_components
from src.service.offline_answers import save_offline_answers


def fail(message: str) -> NoReturn:
    """Print a message for the person running the script and stop with exit code 1."""
    print(message)
    sys.exit(1)


def parse_args() -> argparse.Namespace:
    """Read the command-line flags."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--latest", type=int, required=True, help="how many recent live cases to read"
    )
    return parser.parse_args()


def main() -> None:
    """Rewrite the offline files and print one line per scenario."""
    args = parse_args()
    if args.latest < 1:
        fail("--latest must be 1 or more")
    try:
        settings = load_settings()
        components = build_components(settings)
    except (ValueError, OSError, PolicyError) as error:
        fail(f"settings problem: {error}")
    try:
        lines = save_offline_answers(
            components.store, settings.synthetic_data_dir, args.latest
        )
    except ValueError as error:
        # A case's scenario is no longer in scenarios.json.
        fail(f"{error}; it is not in data/synthetic/scenarios.json")
    if not lines:
        fail("no decided live cases from a scenario in the case store")
    for line in lines:
        print(line)


if __name__ == "__main__":
    main()
