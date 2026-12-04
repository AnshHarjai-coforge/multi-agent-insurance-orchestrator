"""The cost and latency report (PRD M.4): plain functions that return table rows.

Everything comes from the trace rows (the case store's attempt events), so the
report and the trace always agree. Retries are measured per agent from its attempt
rows. Percentiles use the nearest-rank method: sort
the values and take the one at position ceil(p / 100 x count), which is always one
of the measured values.
"""

import math

from src.schemas.case import CaseRecord
from src.schemas.common import AgentName
from src.schemas.cost_report import AgentCostRow, CaseCostRow, CostSummary
from src.schemas.trace import TraceRow


def nearest_rank(values: list[float], percent: int) -> float:
    """Return the value below which `percent` % of the values fall (nearest rank).

    With 13 values, p95 is the largest: ceil(0.95 x 13) = 13.

    Raises:
        ValueError: there are no values.
    """
    if not values:
        raise ValueError("no values to take a percentile of")
    ordered = sorted(values)
    position = math.ceil(percent * len(ordered) / 100)
    return ordered[position - 1]


def case_wall_ms(case: CaseRecord) -> int:
    """Return a decided case's wall-clock time, submit to decision, in milliseconds.

    Raises:
        ValueError: the case has no decision yet.
    """
    if case.decided_at is None:
        raise ValueError(f"case {case.case_id} has no decision")
    gap = case.decided_at - case.submitted_at
    return round(gap.total_seconds() * 1000)


def case_cost_row(case: CaseRecord, rows: list[TraceRow]) -> CaseCostRow:
    """Measure one decided case from its trace rows.

    A skipped agent's row has no duration and no call, so it adds nothing.

    Raises:
        ValueError: the case has no decision yet.
    """
    if case.outcome is None:
        raise ValueError(f"case {case.case_id} has no decision")
    agent_ms = 0
    llm_ms = 0
    llm_calls = 0
    input_tokens = 0
    output_tokens = 0
    cost_usd = 0.0
    for row in rows:
        if row.duration_ms is not None:
            agent_ms = agent_ms + row.duration_ms
        # Only an attempt whose model call succeeded has a call time.
        if row.llm_duration_ms is not None:
            llm_ms = llm_ms + row.llm_duration_ms
            llm_calls = llm_calls + 1
        if row.input_tokens is not None and row.output_tokens is not None:
            input_tokens = input_tokens + row.input_tokens
            output_tokens = output_tokens + row.output_tokens
        if row.cost_usd is not None:
            cost_usd = cost_usd + row.cost_usd
    return CaseCostRow(
        case_id=case.case_id,
        scenario_id=case.scenario_id,
        outcome=case.outcome,
        wall_ms=case_wall_ms(case),
        agent_ms=agent_ms,
        llm_ms=llm_ms,
        llm_calls=llm_calls,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost_usd,
        retries=retry_count(rows),
        retry_overhead_ms=retry_overhead_ms(rows),
        retry_cost_usd=retry_cost_usd(rows),
        unknown_token_attempts=unknown_token_attempts(rows),
    )


def attempts_by_agent(rows: list[TraceRow]) -> dict[AgentName, list[TraceRow]]:
    """Return each agent's attempt rows in the order they ran, leaving out skips."""
    attempts: dict[AgentName, list[TraceRow]] = {}
    for row in rows:
        if row.attempt is None:
            continue
        if row.agent not in attempts:
            attempts[row.agent] = []
        attempts[row.agent].append(row)
    return attempts


def retry_count(rows: list[TraceRow]) -> int:
    """Count the attempts beyond each agent's first, over all the agents."""
    retries = 0
    attempts = attempts_by_agent(rows)
    for agent in attempts:
        retries = retries + len(attempts[agent]) - 1
    return retries


def retry_overhead_ms(rows: list[TraceRow]) -> int:
    """Return the time retries added: each agent's first to last attempt start.

    That span holds the failed attempts and the waits between them, which an
    agent that succeeds at once never spends.
    """
    overhead_ms = 0
    attempts = attempts_by_agent(rows)
    for agent in attempts:
        first = attempts[agent][0]
        last = attempts[agent][-1]
        gap = last.started_at - first.started_at
        overhead_ms = overhead_ms + round(gap.total_seconds() * 1000)
    return overhead_ms


def retry_cost_usd(rows: list[TraceRow]) -> float:
    """Add up the measured cost of each agent's attempts before its last one.

    A timed-out attempt has no cost (its tokens are unknown), so it adds nothing.
    """
    cost_usd = 0.0
    attempts = attempts_by_agent(rows)
    for agent in attempts:
        for row in attempts[agent][:-1]:
            if row.cost_usd is not None:
                cost_usd = cost_usd + row.cost_usd
    return cost_usd


def unknown_token_attempts(rows: list[TraceRow]) -> int:
    """Count the timed-out attempts, whose tokens and so cost are unknown (R7).

    Only a timeout leaves the tokens unknown: an attempt that failed before any
    call (for example a contract error) cost nothing, and other failed calls
    carry their tokens on the error.
    """
    count = 0
    for row in rows:
        if row.status == "failed" and row.error_type == "timeout":
            count = count + 1
    return count


def agent_cost_rows(all_rows: list[list[TraceRow]]) -> list[AgentCostRow]:
    """Measure each agent over every case's trace rows, in pipeline order.

    Only attempts that finished count; an agent that never ran gets no row.
    """
    attempts: dict[AgentName, list[TraceRow]] = {}
    for agent in AgentName:
        attempts[agent] = []
    total_cost = 0.0
    for rows in all_rows:
        for row in rows:
            # A skipped or unfinished row has no duration to measure.
            if row.duration_ms is None:
                continue
            attempts[row.agent].append(row)
            if row.cost_usd is not None:
                total_cost = total_cost + row.cost_usd
    report = []
    # AgentName lists the agents in the order the pipeline runs them.
    for agent in AgentName:
        if attempts[agent]:
            report.append(agent_cost_row(agent, attempts[agent], total_cost))
    return report


def agent_cost_row(
    agent: AgentName, rows: list[TraceRow], total_cost: float
) -> AgentCostRow:
    """Measure one agent's finished attempts; total_cost is every agent's cost."""
    durations: list[float] = []
    llm_durations: list[float] = []
    input_tokens = 0
    output_tokens = 0
    cost_usd = 0.0
    for row in rows:
        if row.duration_ms is not None:
            durations.append(row.duration_ms)
        if row.llm_duration_ms is not None:
            llm_durations.append(row.llm_duration_ms)
        if row.input_tokens is not None and row.output_tokens is not None:
            input_tokens = input_tokens + row.input_tokens
            output_tokens = output_tokens + row.output_tokens
        if row.cost_usd is not None:
            cost_usd = cost_usd + row.cost_usd
    mean_llm_ms = 0.0
    if llm_durations:
        mean_llm_ms = sum(llm_durations) / len(llm_durations)
    cost_share = 0.0
    if total_cost > 0:
        cost_share = cost_usd / total_cost
    return AgentCostRow(
        agent=agent,
        attempts=len(rows),
        mean_ms=sum(durations) / len(durations),
        p50_ms=round(nearest_rank(durations, 50)),
        p95_ms=round(nearest_rank(durations, 95)),
        mean_llm_ms=mean_llm_ms,
        llm_calls=len(llm_durations),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost_usd,
        cost_share=cost_share,
    )


def cost_summary(cases: list[CaseRecord], case_rows: list[CaseCostRow]) -> CostSummary:
    """Add up the per-case rows: latency and cost mean, p50, p95 and total.

    Raises:
        ValueError: there are no cases.
    """
    if not case_rows:
        raise ValueError("no cases")
    walls: list[float] = []
    costs: list[float] = []
    for row in case_rows:
        walls.append(row.wall_ms)
        costs.append(row.cost_usd)
    total_cost = sum(costs)
    return CostSummary(
        cases=len(case_rows),
        mean_wall_ms=sum(walls) / len(walls),
        p50_wall_ms=round(nearest_rank(walls, 50)),
        p95_wall_ms=round(nearest_rank(walls, 95)),
        total_cost_usd=total_cost,
        mean_cost_usd=total_cost / len(costs),
        p95_cost_usd=nearest_rank(costs, 95),
        cases_per_hour=cases_per_hour(cases),
    )


def cases_per_hour(cases: list[CaseRecord]) -> float:
    """Return how many cases were decided per hour, first submission to last decision.

    Returns 0 when no time passed at all, which only happens with a fixed test
    clock.

    Raises:
        ValueError: there are no cases, or one has no decision.
    """
    if not cases:
        raise ValueError("no cases")
    first_submitted = cases[0].submitted_at
    last_decided = cases[0].submitted_at
    for case in cases:
        if case.decided_at is None:
            raise ValueError(f"case {case.case_id} has no decision")
        if case.submitted_at < first_submitted:
            first_submitted = case.submitted_at
        if case.decided_at > last_decided:
            last_decided = case.decided_at
    span_hours = (last_decided - first_submitted).total_seconds() / 3600
    if span_hours == 0:
        return 0.0
    return len(cases) / span_hours
