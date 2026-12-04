"""The Case Detail page: one case's header and seven tabs (PRD L, FR-10).

Every tab reads the case's final state and events through the service. Cases
saved before Phase 8 hold only the reason code in their escalation; the tabs
read it as plain data, so they still show.
"""

import streamlit as st
from pydantic import JsonValue

from src.config import Settings
from src.schemas.case import CaseRecord
from src.schemas.recommendation import Recommendation
from src.schemas.trace import CaseEvent
from src.service.build import Components
from src.service.case_service import (
    get_case,
    get_case_events,
    list_cases,
    trace_rows,
)
from src.service.cost_report import case_cost_row
from src.service.evidence_view import as_object
from src.ui.case_tabs import (
    show_application_tab,
    show_cost_tab,
    show_decision_tab,
    show_risk_tab,
)
from src.ui.trace_tabs import (
    show_evidence_tab,
    show_full_trace_tab,
    show_pipeline_trace_tab,
)
from src.ui.widgets import mode_label

TABS = [
    "Decision",
    "Risk",
    "Evidence",
    "Application & Facts",
    "Pipeline Trace",
    "Full Trace",
    "Cost",
]


def show_case_detail(settings: Settings, components: Components) -> None:
    """Show one case: the case picker, the header, then the seven tabs."""
    st.title("Case Detail")
    cases = list_cases(components.store, None)
    if not cases:
        st.info("No cases yet. Run one on the New Case page.")
        return
    case = get_case(components.store, choose_case_id(cases))
    events = get_case_events(components.store, case.case_id)
    show_header(case, events)
    if case.final_state is None:
        st.warning("This case has no decision: it is still running, or it stopped.")
        show_pipeline_trace_tab(case, events, settings)
        return
    final_state = case.final_state
    tabs = st.tabs(TABS)
    with tabs[0]:
        show_decision_tab(final_state)
    with tabs[1]:
        score = components.policy.score
        bands = components.policy.bands
        show_risk_tab(
            final_state,
            score.min,
            score.max,
            bands.approve_max,
            bands.deny_min,
            bands.borderline_margin,
        )
    with tabs[2]:
        show_evidence_tab(final_state)
    with tabs[3]:
        show_application_tab(final_state)
    with tabs[4]:
        show_pipeline_trace_tab(case, events, settings)
    with tabs[5]:
        show_full_trace_tab(final_state)
    with tabs[6]:
        show_cost_tab(case, events, settings.max_attempts)


def choose_case_id(cases: list[CaseRecord]) -> str:
    """Show the case picker, newest first; return the chosen case's ID.

    The ?case= link from New Case chooses the case; picking another updates it.
    """
    labels = []
    case_ids = []
    for index in range(len(cases) - 1, -1, -1):
        case = cases[index]
        scenario = "file"
        if case.scenario_id is not None:
            scenario = case.scenario_id
        ending = str(case.status)
        if case.outcome is not None:
            ending = str(case.outcome)
        mode = mode_label(case.llm_mode)
        labels.append(f"{case.case_id} · {scenario} · {mode} · {ending}")
        case_ids.append(case.case_id)
    first = 0
    if "case" in st.query_params and st.query_params["case"] in case_ids:
        first = case_ids.index(st.query_params["case"])
    chosen = st.selectbox("Case", labels, index=first)
    case_id = case_ids[labels.index(chosen)]
    st.query_params["case"] = case_id
    return case_id


def show_header(case: CaseRecord, events: list[CaseEvent]) -> None:
    """Show the IDs, outcome, who decided, latency, tokens and cost."""
    scenario = "from a file"
    if case.scenario_id is not None:
        scenario = case.scenario_id
    policy = ""
    if case.final_state is not None:
        decision = as_object(case.final_state["system_decision"])
        policy = f" · policy {decision['policy_version']}"
    st.caption(
        f"{case.application_id} · {scenario} · {mode_label(case.llm_mode)} · "
        f"submitted {case.submitted_at:%Y-%m-%d %H:%M:%S} UTC · {case.status}{policy}"
    )
    if case.final_state is None or case.outcome is None:
        return
    measured = case_cost_row(case, trace_rows(events))
    columns = st.columns(5)
    columns[0].metric("Outcome", str(case.outcome))
    columns[1].metric("Decided by", decided_by(case.final_state))
    columns[2].metric("Total latency", f"{measured.wall_ms / 1000:.1f} s")
    columns[3].metric(
        "Tokens in / out",
        f"{thousands(measured.input_tokens)} / {thousands(measured.output_tokens)}",
    )
    columns[4].metric("Cost", f"${measured.cost_usd:.4f}")


def thousands(count: int) -> str:
    """Return a token count short enough for a metric, for example 16.5k."""
    if count < 1000:
        return str(count)
    return f"{count / 1000:.1f}k"


def decided_by(final_state: dict[str, JsonValue]) -> str:
    """Return what set the outcome: the escalation, the gates, or the recommendation."""
    if final_state["escalation"] != {}:
        return "Escalation"
    recommendation = Recommendation.model_validate(final_state["recommendation"])
    if recommendation.override_reason is not None:
        return "Override"
    gates = []
    for gate in recommendation.gates_fired:
        gates.append(str(gate.gate_id))
    if gates:
        return "Gate " + ", ".join(gates)
    # Inside the allowed outcomes, the Recommendation agent chose.
    return "Agent"
