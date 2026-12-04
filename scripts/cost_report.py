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
from src.schemas.cost_report import AgentCostRow, CaseCostRow, CostSummary
from src.schemas.trace import TraceRow
from src.service.build import build_components
from src.service.case_service import get_case_events, latest_live_cases, trace_rows
from src.service.cost_report import agent_cost_rows, case_cost_row, cost_summary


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


def seconds(milliseconds: float) -> str:
    """Return a duration in seconds with one decimal."""
    return f"{milliseconds / 1000:.1f}"


def dollars(cost_usd: float) -> str:
    """Return a cost in USD with four decimals."""
    return f"{cost_usd:.4f}"


def case_table(rows: list[CaseCostRow]) -> list[list[str]]:
    """Return the per-case table: a heading line, then one line per case."""
    lines = [
        [
            "case",
            "scenario",
            "outcome",
            "wall s",
            "agents s",
            "LLM s",
            "Python ms",
            "calls",
            "in tokens",
            "out tokens",
            "cost $",
            "retries",
            "retry s",
            "retry $",
            "unknown tokens",
        ]
    ]
    for row in rows:
        lines.append(
            [
                row.case_id,
                str(row.scenario_id),
                row.outcome,
                seconds(row.wall_ms),
                seconds(row.agent_ms),
                seconds(row.llm_ms),
                # The agents' time not spent waiting for the model; it is only a
                # few milliseconds, so seconds would show 0.0.
                str(row.agent_ms - row.llm_ms),
                str(row.llm_calls),
                str(row.input_tokens),
                str(row.output_tokens),
                dollars(row.cost_usd),
                str(row.retries),
                seconds(row.retry_overhead_ms),
                dollars(row.retry_cost_usd),
                str(row.unknown_token_attempts),
            ]
        )
    return lines


def unknown_tokens_note(rows: list[CaseCostRow]) -> str | None:
    """Return a note on attempts whose tokens are unknown, or None if there are none."""
    count = 0
    for row in rows:
        count = count + row.unknown_token_attempts
    if count == 0:
        return None
    return (
        f"{count} failed attempts have unknown tokens (timeouts); their cost is "
        "unknown and not included. Simulated timeouts cost nothing."
    )


def agent_table(rows: list[AgentCostRow]) -> list[list[str]]:
    """Return the per-agent table: a heading line, then one line per agent."""
    lines = [
        [
            "agent",
            "attempts",
            "mean s",
            "p50 s",
            "p95 s",
            "mean LLM s",
            "in tokens",
            "out tokens",
            "cost $",
            "cost share",
        ]
    ]
    for row in rows:
        lines.append(
            [
                row.agent,
                str(row.attempts),
                seconds(row.mean_ms),
                seconds(row.p50_ms),
                seconds(row.p95_ms),
                seconds(row.mean_llm_ms),
                str(row.input_tokens),
                str(row.output_tokens),
                dollars(row.cost_usd),
                f"{row.cost_share * 100:.0f}%",
            ]
        )
    return lines


def summary_table(summary: CostSummary) -> list[list[str]]:
    """Return the totals table: a heading line and one line of values."""
    return [
        [
            "cases",
            "mean wall s",
            "p50 wall s",
            "p95 wall s",
            "total $",
            "mean $ per case",
            "p95 $ per case",
            "cases per hour",
        ],
        [
            str(summary.cases),
            seconds(summary.mean_wall_ms),
            seconds(summary.p50_wall_ms),
            seconds(summary.p95_wall_ms),
            dollars(summary.total_cost_usd),
            dollars(summary.mean_cost_usd),
            dollars(summary.p95_cost_usd),
            f"{summary.cases_per_hour:.0f}",
        ],
    ]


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
    print(f"### {title}\n")
    print("| " + " | ".join(lines[0]) + " |")
    print("|" + "---|" * len(lines[0]))
    for line in lines[1:]:
        print("| " + " | ".join(line) + " |")
    print()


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
