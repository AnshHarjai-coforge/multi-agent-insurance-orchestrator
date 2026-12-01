"""Check the synthetic dataset and the underwriting policy file.

Usage: uv run python scripts/validate_data.py [--data-dir DIR] [--policy FILE]
Exits with 0 when everything is valid and 1 when any problem is found.
"""

import argparse
import sys
from pathlib import Path

from src.config import load_settings
from src.evidence.dataset import check_dataset
from src.rules.policy import check_policy_file


def parse_args(default_data_dir: Path, default_policy: Path) -> argparse.Namespace:
    """Read the command-line flags; the defaults come from Settings."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", type=Path, default=default_data_dir)
    parser.add_argument("--policy", type=Path, default=default_policy)
    return parser.parse_args()


def main() -> None:
    """Run both checks, print every problem, and set the exit code."""
    settings = load_settings()
    args = parse_args(settings.synthetic_data_dir, settings.policy_path)

    problems = check_dataset(args.data_dir) + check_policy_file(args.policy)

    for problem in problems:
        print(problem)
    if problems:
        print(f"\n{len(problems)} problem(s) found.")
        sys.exit(1)
    print(f"Dataset {args.data_dir} and policy {args.policy} are valid.")


if __name__ == "__main__":
    main()
