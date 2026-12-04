"""Print expected versus actual results per scenario for the latest live cases.

Usage: uv run python scripts/outcome_report.py --latest 18 [--markdown]
One row per scenario: the outcome the catalogue expects, each run's outcome, how
many runs matched the expected outcome and reason codes, how many considerations
Risk scoring marked for human review, and how many model items the checks
rejected. Built to compare runs before and after a prompt change. Makes no LLM call.
"""

import argparse
import sys
from typing import NoReturn

from rich.console import Console
from rich.table import Table

from src.config import load_settings
from src.rules.policy import PolicyError
from src.schemas.outcome_report import ScenarioOutcomeRow
from src.service.build import build_components
from src.service.case_service import latest_live_cases
from src.service.outcome_report import scenario_outcome_rows


def fail(message: str) -> NoReturn:
    """Print a message for the person running the script and stop with exit code 1."""
    print(message)
    sys.exit(1)


def parse_args() -> argparse.Namespace:
    """Read the command-line flags."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--latest", type=int, required=True, help="how many recent live cases"
    )
    parser.add_argument("--markdown", action="store_true", help="print Markdown")
    return parser.parse_args()


def table_lines(rows: list[ScenarioOutcomeRow]) -> list[list[str]]:
    """Return the table: a heading line, then one line per scenario."""
    lines = [
        [
            "scenario",
            "expected",
            "outcome of each run",
            "matched",
            "review flags",
            "rejected items",
        ]
    ]
    for row in rows:
        outcomes = []
        for outcome in row.outcomes:
            outcomes.append(str(outcome))
        lines.append(
            [
                row.scenario_id,
                row.expected_outcome,
                ", ".join(outcomes),
                f"{row.matched}/{row.runs}",
                str(row.review_flags),
                str(row.rejected_items),
            ]
        )
    return lines


def totals_line(rows: list[ScenarioOutcomeRow]) -> str:
    """Return one line with the totals over every scenario."""
    runs = 0
    matched = 0
    review_flags = 0
    rejected_items = 0
    for row in rows:
        runs = runs + row.runs
        matched = matched + row.matched
        review_flags = review_flags + row.review_flags
        rejected_items = rejected_items + row.rejected_items
    return (
        f"matched {matched} of {runs} runs; {review_flags} review flags; "
        f"{rejected_items} rejected items"
    )


def print_rich(lines: list[list[str]], totals: str) -> None:
    """Print the table in the terminal; the first line holds the headings."""
    table = Table(title="Expected versus actual, per scenario", caption=totals)
    for heading in lines[0]:
        table.add_column(heading)
    for line in lines[1:]:
        table.add_row(*line)
    Console().print(table)


def print_markdown(lines: list[list[str]], totals: str) -> None:
    """Print the table as Markdown; the first line holds the headings."""
    print("| " + " | ".join(lines[0]) + " |")
    print("|" + "---|" * len(lines[0]))
    for line in lines[1:]:
        print("| " + " | ".join(line) + " |")
    print(f"\nTotal: {totals}")


def main() -> None:
    """Compare the latest live cases with their scenarios' expected results."""
    args = parse_args()
    if args.latest < 1:
        fail("--latest must be 1 or more")
    try:
        settings = load_settings()
        components = build_components(settings)
    except (ValueError, OSError, PolicyError) as error:
        fail(f"settings problem: {error}")
    cases = latest_live_cases(components.store, args.latest)
    rows = scenario_outcome_rows(cases, settings.synthetic_data_dir)
    if not rows:
        fail("no decided live cases from a scenario in the case store")
    lines = table_lines(rows)
    if args.markdown:
        print_markdown(lines, totals_line(rows))
    else:
        print_rich(lines, totals_line(rows))


if __name__ == "__main__":
    main()
