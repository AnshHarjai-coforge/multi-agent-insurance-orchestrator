"""The cost and latency report (PRD M.4): plain functions that return table rows.

Everything comes from the trace (the case store's attempt events), so the report
and the trace always agree. Percentiles use the nearest-rank method: sort the
values and take the one at position ceil(p / 100 x count).
"""

from src.schemas.case import CaseRecord
from src.schemas.cost_report import AgentCostRow, CaseCostRow, CostSummary
from src.schemas.trace import TraceRow


def nearest_rank(values: list[float], percent: int) -> float:
    """Return the value below which `percent` % of the values fall (nearest rank).

    Raises:
        ValueError: there are no values.
    """
    raise NotImplementedError


def case_cost_row(case: CaseRecord, rows: list[TraceRow]) -> CaseCostRow:
    """Measure one decided case from its trace rows."""
    raise NotImplementedError


def agent_cost_rows(all_rows: list[list[TraceRow]]) -> list[AgentCostRow]:
    """Measure each agent over every case's trace rows, in pipeline order."""
    raise NotImplementedError


def cost_summary(cases: list[CaseRecord], case_rows: list[CaseCostRow]) -> CostSummary:
    """Add up the per-case rows: latency and cost mean, p50, p95 and total."""
    raise NotImplementedError
