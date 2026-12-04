"""Print a case's trace: one row per agent attempt, or every event with --json.

Usage: uv run python scripts/show_trace.py C-20261203-1A2B3C4D [--json]
The table shows each attempt's status, start, duration, model, tokens, cost and
error, and a skipped agent as "skipped"; the decision is printed under it.
--json prints every event in full, with what each agent received and produced.
"""

import argparse
import json
import sys
from typing import NoReturn

from rich.console import Console
from rich.table import Table

from src.config import load_settings
from src.rules.policy import PolicyError
from src.schemas.case import CaseRecord, SystemDecision
from src.schemas.trace import CaseEvent, TraceRow
from src.service.build import build_components
from src.service.case_service import get_case, get_case_events, trace_rows


def fail(message: str) -> NoReturn:
    """Print a message for the person running the script and stop with exit code 1."""
    print(message)
    sys.exit(1)


def parse_args() -> argparse.Namespace:
    """Read the command-line flags."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("case_id", help="for example C-20261203-1A2B3C4D")
    parser.add_argument("--json", action="store_true", help="print every event")
    return parser.parse_args()


def cell(value: object) -> str:
    """Return a table cell's text: "-" for a missing value."""
    if value is None:
        return "-"
    return str(value)


def seconds(duration_ms: int | None) -> str:
    """Return a duration in seconds with one decimal, or "-" while unfinished."""
    if duration_ms is None:
        return "-"
    return f"{duration_ms / 1000:.1f}"


def dollars(cost_usd: float | None) -> str:
    """Return a cost with four decimals, or "-" when it is unknown or there was none."""
    if cost_usd is None:
        return "-"
    return f"{cost_usd:.4f}"


def attempt_table(rows: list[TraceRow]) -> Table:
    """Build the trace table with one line per agent attempt (PRD M.1)."""
    table = Table()
    headings = ["agent", "attempt", "status", "started (UTC)", "seconds"]
    headings = headings + ["deployment", "in tokens", "out tokens", "cost $", "error"]
    for heading in headings:
        table.add_column(heading)
    for row in rows:
        table.add_row(
            row.agent,
            cell(row.attempt),
            row.status,
            row.started_at.strftime("%H:%M:%S.%f")[:-3],
            seconds(row.duration_ms),
            cell(row.deployment),
            cell(row.input_tokens),
            cell(row.output_tokens),
            dollars(row.cost_usd),
            cell(row.error_type),
        )
    return table


def print_events(events: list[CaseEvent]) -> None:
    """Print every event as JSON, in order."""
    dumped = []
    for event in events:
        dumped.append(event.model_dump(mode="json"))
    print(json.dumps(dumped, indent=2, ensure_ascii=False))


def print_header(record: CaseRecord) -> None:
    """Print which case this is, and whether it is still running or decided."""
    status = f"{record.status}"
    if record.decided_at is None:
        status = f"{status} (still running, or it crashed)"
    else:
        status = f"{status} at {record.decided_at:%Y-%m-%d %H:%M:%S} UTC"
    print(
        f"case {record.case_id}: application {record.application_id}, "
        f"scenario {record.scenario_id}, llm={record.llm_mode}, {status}"
    )
    if record.langsmith_run_id is not None:
        print(f"LangSmith root run: {record.langsmith_run_id}")


def print_decision(record: CaseRecord) -> None:
    """Print the case's decision and why, once it has one."""
    if record.final_state is None:
        return
    decision = SystemDecision.model_validate(record.final_state["system_decision"])
    print(
        f"decision: {decision.outcome} ({', '.join(decision.reason_codes)}), "
        f"policy {decision.policy_version}"
    )


def main() -> None:
    """Print the chosen case's trace."""
    args = parse_args()
    try:
        # A typo in the env file fails in load_settings with a ValueError.
        components = build_components(load_settings())
    except (ValueError, OSError, PolicyError) as error:
        fail(f"settings problem: {error}")
    try:
        record = get_case(components.store, args.case_id)
    except KeyError:
        fail(f"no case {args.case_id} in the case store")
    events = get_case_events(components.store, args.case_id)
    if args.json:
        print_events(events)
        return
    print_header(record)
    Console().print(attempt_table(trace_rows(events)))
    print_decision(record)


if __name__ == "__main__":
    main()
