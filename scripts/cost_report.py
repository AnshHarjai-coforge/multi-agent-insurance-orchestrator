"""Print the cost and latency tables of the latest live cases (PRD M.4).

Usage: uv run python scripts/cost_report.py --latest 13 [--markdown]
Three tables: one row per case, one row per agent, and the totals. Only decided
live (foundry) cases count; fake runs cost nothing and are left out. --markdown
prints the same tables as Markdown, for docs/cost-latency-analysis.md. A timed-out
attempt's tokens are unknown, so its cost is not included; a note says how many.
Makes no LLM call.
"""

import argparse
import sys
from typing import NoReturn

from rich.console import Console
from rich.table import Table

from src.config import load_settings
from src.rules.policy import PolicyError
from src.schemas.trace import TraceRow
from src.service.build import build_components
from src.service.case_service import get_case_events, latest_live_cases, trace_rows
from src.service.cost_report import agent_cost_rows, case_cost_row, cost_summary
from src.service.report_tables import (
    agent_table,
    case_table,
    markdown_table,
    summary_table,
    unknown_tokens_note,
)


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


def print_rich(title: str, lines: list[list[str]]) -> None:
    """Print a table in the terminal; the first line holds the headings."""
    table = Table(title=title)
    for heading in lines[0]:
        table.add_column(heading)
    for line in lines[1:]:
        table.add_row(*line)
    Console().print(table)


def print_markdown(title: str, lines: list[list[str]]) -> None:
    """Print a table as Markdown; the first line holds the headings."""
    print(markdown_table(title, lines))


def show(title: str, lines: list[list[str]], markdown: bool) -> None:
    """Print one table as Markdown or as a terminal table."""
    if markdown:
        print_markdown(title, lines)
    else:
        print_rich(title, lines)


def main() -> None:
    """Measure the latest live cases and print the three tables."""
    args = parse_args()
    if args.latest < 1:
        fail("--latest must be 1 or more")
    try:
        components = build_components(load_settings())
    except (ValueError, OSError, PolicyError) as error:
        fail(f"settings problem: {error}")
    cases = latest_live_cases(components.store, args.latest)
    if not cases:
        fail("no decided live cases in the case store")
    case_rows = []
    all_rows: list[list[TraceRow]] = []
    for case in cases:
        rows = trace_rows(get_case_events(components.store, case.case_id))
        all_rows.append(rows)
        case_rows.append(case_cost_row(case, rows))
    show(f"Per case ({len(cases)} live cases)", case_table(case_rows), args.markdown)
    note = unknown_tokens_note(case_rows)
    if note is not None:
        print(f"{note}\n")
    show("Per agent", agent_table(agent_cost_rows(all_rows)), args.markdown)
    show("All cases", summary_table(cost_summary(cases, case_rows)), args.markdown)


if __name__ == "__main__":
    main()
