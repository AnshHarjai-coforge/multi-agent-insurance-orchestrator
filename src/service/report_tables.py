"""The cost report's tables as text (PRD M.4), for scripts/cost_report.py and the app.

Each table is a list of lines, the first holding the headings, so the same table
can be printed in the terminal, written as Markdown or saved as CSV.
"""

import csv
import io

from src.schemas.cost_report import AgentCostRow, CaseCostRow, CostSummary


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


def markdown_table(title: str, lines: list[list[str]]) -> str:
    """Return a table as Markdown under a heading; the first line holds the headings."""
    text = f"### {title}\n\n"
    text = text + "| " + " | ".join(lines[0]) + " |\n"
    text = text + "|" + "---|" * len(lines[0]) + "\n"
    for line in lines[1:]:
        text = text + "| " + " | ".join(line) + " |\n"
    return text


def csv_text(lines: list[list[str]]) -> str:
    """Return a table as CSV text; the first line holds the headings.

    The csv module quotes a value that holds a comma or a quote.
    """
    # csv writes to a file-like object; StringIO is one held in memory.
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    for line in lines:
        writer.writerow(line)
    return buffer.getvalue()
