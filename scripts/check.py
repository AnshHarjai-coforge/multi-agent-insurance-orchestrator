"""Run the same checks as CI: format, lint, types, tests and coverage.

Usage: uv run python scripts/check.py
"""

import subprocess
import sys
from pathlib import Path

# Worked out here instead of imported from src, so the checks still run when src
# itself is broken.
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Each tool is started as `python -m <tool>` with this script's interpreter,
# so the versions installed in the project's virtual environment are the ones used.
# pytest also measures coverage (its floor is in pyproject.toml) and writes a JUnit
# file, the per-test results CI keeps; reports/ is git-ignored.
CHECKS = [
    ["ruff", "format", "--check", "."],
    ["ruff", "check", "."],
    ["mypy", "src"],
    [
        "pytest",
        "-m",
        "not live",
        "--cov",
        "--cov-report=term",
        "--junitxml=reports/junit.xml",
    ],
]


def run_checks() -> int:
    """Run each check in order; return the first failing exit code, or 0 if all pass."""
    for check in CHECKS:
        print(f"\n=== {' '.join(check)} ===", flush=True)
        command = [sys.executable, "-m"] + check
        result = subprocess.run(command, cwd=PROJECT_ROOT)
        if result.returncode != 0:
            print(f"\nFAILED: {' '.join(check)}")
            return result.returncode
    print("\nAll checks passed.")
    return 0


def main() -> None:
    """Exit with the result of the checks so CI marks the run as failed or passed."""
    sys.exit(run_checks())


if __name__ == "__main__":
    main()
