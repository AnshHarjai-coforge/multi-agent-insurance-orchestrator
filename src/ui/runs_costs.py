"""The Runs & Costs page: every case, and live cost and latency (PRD L, FR-11).

Only decided live cases are measured (ADR-0004): offline replays cost nothing and
their timings mean nothing. The figures come from the same functions as
scripts/cost_report.py, so the page and the report always agree.
"""

import streamlit as st

from src.config import Settings
from src.schemas.case import CaseRecord
from src.schemas.cost_report import AgentCostRow, CaseCostRow, CostSummary
from src.schemas.trace import TraceRow
from src.service.build import Components
from src.service.case_service import (
    get_case_events,
    latest_live_cases,
    list_cases,
    trace_rows,
)
from src.service.cost_report import agent_cost_rows, case_cost_row, cost_summary
from src.service.report_tables import (
    agent_table,
    case_table,
    csv_text,
    markdown_table,
    summary_table,
    unknown_tokens_note,
)
from src.ui.widgets import agent_title, as_table, mode_label


def show_runs_costs(settings: Settings, components: Components) -> None:
    """Show the run table, the live aggregates, and the exports."""
    st.title("Runs & Costs")
    cases = list_cases(components.store, None)
    if not cases:
        st.info("No cases yet. Run one on the New Case page.")
        return
    st.subheader("Runs")
    st.dataframe(
        run_table(filter_cases(cases)), hide_index=True, alt="Every case, newest first"
    )
    st.subheader("Live cost and latency")
    live = latest_live_cases(components.store, len(cases))
    if not live:
        st.info(
            "No decided live cases yet. Cost and latency are measured only on "
            "live runs (LLM_MODE=foundry); offline replays cost nothing."
        )
        return
    case_rows = []
    all_rows: list[list[TraceRow]] = []
    for case in live:
        rows = trace_rows(get_case_events(components.store, case.case_id))
        all_rows.append(rows)
        case_rows.append(case_cost_row(case, rows))
    summary = cost_summary(live, case_rows)
    agents = agent_cost_rows(all_rows)
    show_summary(summary)
    show_agents(agents)
    show_retries(case_rows)
    show_exports(case_rows, agents, summary)


def filter_cases(cases: list[CaseRecord]) -> list[CaseRecord]:
    """Show the filters; return the cases that pass them, newest first."""
    columns = st.columns(3)
    outcomes = columns[0].multiselect("Outcome", ["APPROVE", "DENY", "REFER"])
    modes = columns[1].multiselect("LLM mode", ["live", "offline replay"])
    statuses = columns[2].multiselect("Status", ["DECIDED", "RUNNING"])
    kept = []
    for index in range(len(cases) - 1, -1, -1):
        case = cases[index]
        if outcomes and str(case.outcome) not in outcomes:
            continue
        if modes and mode_label(case.llm_mode) not in modes:
            continue
        if statuses and str(case.status) not in statuses:
            continue
        kept.append(case)
    return kept


def run_table(cases: list[CaseRecord]) -> dict[str, list[str]]:
    """Return one row per case: IDs, mode, status, outcome and submission time."""
    table: dict[str, list[str]] = {
        "case": [],
        "scenario": [],
        "mode": [],
        "status": [],
        "outcome": [],
        "submitted (UTC)": [],
    }
    for case in cases:
        table["case"].append(case.case_id)
        table["scenario"].append(str(case.scenario_id))
        table["mode"].append(mode_label(case.llm_mode))
        table["status"].append(str(case.status))
        outcome = "—"
        if case.outcome is not None:
            outcome = str(case.outcome)
        table["outcome"].append(outcome)
        table["submitted (UTC)"].append(f"{case.submitted_at:%Y-%m-%d %H:%M:%S}")
    return table


def show_summary(summary: CostSummary) -> None:
    """Show the totals: cases, latency p50 and p95, and cost."""
    columns = st.columns(5)
    columns[0].metric("Live cases", summary.cases)
    columns[1].metric("Latency p50", f"{summary.p50_wall_ms / 1000:.1f} s")
    columns[2].metric("Latency p95", f"{summary.p95_wall_ms / 1000:.1f} s")
    columns[3].metric("Mean cost", f"${summary.mean_cost_usd:.4f}")
    columns[4].metric("Total cost", f"${summary.total_cost_usd:.2f}")


def show_agents(agents: list[AgentCostRow]) -> None:
    """Show each agent's cost and mean time as charts, then the per-agent table."""
    st.markdown("**Per agent**")
    names = []
    costs = []
    seconds = []
    for agent in agents:
        names.append(agent_title(agent.agent))
        costs.append(agent.cost_usd)
        seconds.append(agent.mean_ms / 1000)
    columns = st.columns(2)
    with columns[0]:
        st.bar_chart(
            {"agent": names, "cost $": costs},
            x="agent",
            y="cost $",
            sort=False,
            alt="Cost per agent across the live cases",
        )
    with columns[1]:
        st.bar_chart(
            {"agent": names, "mean s": seconds},
            x="agent",
            y="mean s",
            sort=False,
            alt="Mean seconds per agent attempt across the live cases",
        )
    st.dataframe(
        as_table(agent_table(agents)),
        hide_index=True,
        alt="Latency, tokens and cost per agent across the live cases",
    )
    st.caption(
        "Every finished attempt counts, so a simulated timeout (0 s) pulls an "
        "agent's mean and p50 down; a real timeout lasts the full LLM timeout."
    )


def show_retries(case_rows: list[CaseCostRow]) -> None:
    """Show the retries over all the live cases and what they cost."""
    retries = 0
    overhead_ms = 0
    retry_cost = 0.0
    for row in case_rows:
        retries = retries + row.retries
        overhead_ms = overhead_ms + row.retry_overhead_ms
        retry_cost = retry_cost + row.retry_cost_usd
    st.markdown("**Retries**")
    columns = st.columns(3)
    columns[0].metric("Retries", retries)
    columns[1].metric("Retry overhead", f"{overhead_ms / 1000:.1f} s")
    columns[2].metric("Retry cost", f"${retry_cost:.4f}")
    note = unknown_tokens_note(case_rows)
    if note is not None:
        st.caption(note)


def show_exports(
    case_rows: list[CaseCostRow], agents: list[AgentCostRow], summary: CostSummary
) -> None:
    """Offer the three report tables as one Markdown file or as CSV files."""
    cases = case_table(case_rows)
    per_agent = agent_table(agents)
    totals = summary_table(summary)
    markdown = (
        markdown_table(f"Per case ({len(case_rows)} live cases)", cases)
        + "\n"
        + markdown_table("Per agent", per_agent)
        + "\n"
        + markdown_table("All cases", totals)
    )
    st.markdown("**Export**")
    # A horizontal container keeps the buttons together in one row.
    with st.container(horizontal=True):
        st.download_button(
            "Markdown",
            markdown,
            "cost-report.md",
            "text/markdown",
            icon=":material/download:",
        )
        st.download_button("Per case CSV", csv_text(cases), "cases.csv", "text/csv")
        st.download_button(
            "Per agent CSV", csv_text(per_agent), "agents.csv", "text/csv"
        )
        st.download_button("Totals CSV", csv_text(totals), "totals.csv", "text/csv")
    with st.expander("Per case table"):
        st.dataframe(
            as_table(cases), hide_index=True, alt="Cost and time per live case"
        )
