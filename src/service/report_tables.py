"""The cost report's tables as text (PRD M.4), for scripts/cost_report.py and the app.

Each table is a list of lines, the first holding the headings, so the same table
can be printed in the terminal, written as Markdown or saved as CSV.
"""

from src.schemas.cost_report import AgentCostRow, CaseCostRow, CostSummary


def seconds(milliseconds: float) -> str:
    """Return a duration in seconds with one decimal."""
    raise NotImplementedError


def dollars(cost_usd: float) -> str:
    """Return a cost in USD with four decimals."""
    raise NotImplementedError


def case_table(rows: list[CaseCostRow]) -> list[list[str]]:
    """Return the per-case table: a heading line, then one line per case."""
    raise NotImplementedError


def unknown_tokens_note(rows: list[CaseCostRow]) -> str | None:
    """Return a note on attempts whose tokens are unknown, or None if there are none."""
    raise NotImplementedError


def agent_table(rows: list[AgentCostRow]) -> list[list[str]]:
    """Return the per-agent table: a heading line, then one line per agent."""
    raise NotImplementedError


def summary_table(summary: CostSummary) -> list[list[str]]:
    """Return the totals table: a heading line and one line of values."""
    raise NotImplementedError


def markdown_table(title: str, lines: list[list[str]]) -> str:
    """Return a table as Markdown under a heading; the first line holds the headings."""
    raise NotImplementedError


def csv_text(lines: list[list[str]]) -> str:
    """Return a table as CSV text; the first line holds the headings."""
    raise NotImplementedError
