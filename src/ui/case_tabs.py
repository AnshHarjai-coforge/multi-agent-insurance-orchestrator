"""Case Detail tabs: Decision, Risk, Application & Facts and Cost (PRD L)."""

import html

import streamlit as st
from pydantic import JsonValue

from src.schemas.case import CaseRecord, SystemDecision
from src.schemas.common import AgentName
from src.schemas.enrichment import EnrichmentResult
from src.schemas.evidence_view import ClaimItem
from src.schemas.intake import IntakeResult
from src.schemas.recommendation import Recommendation
from src.schemas.risk import EligibilityHit, RiskAssessment
from src.schemas.trace import CaseEvent
from src.service.case_service import trace_rows
from src.service.cost_report import case_cost_row
from src.service.evidence_view import as_object, model_items, rule_items
from src.service.progress import agent_progress, escalation_line
from src.service.report_tables import unknown_tokens_note
from src.ui.widgets import agent_title, show_outcome_banner


def show_bullets(title: str, lines: list[str]) -> None:
    """Show a titled list, or nothing when it is empty."""
    if not lines:
        return
    st.markdown(f"**{title}**")
    for line in lines:
        st.markdown(f"- {line}")


# ---------- Decision ----------


def show_decision_tab(final_state: dict[str, JsonValue]) -> None:
    """Show the gates, the model's proposal against the outcome, and the checklist."""
    decision = SystemDecision.model_validate(final_state["system_decision"])
    reasons = []
    for code in decision.reason_codes:
        reasons.append(str(code))
    show_outcome_banner(str(decision.outcome), reasons)
    escalation = as_object(final_state["escalation"])
    if escalation != {}:
        st.warning("Escalated to a human: " + escalation_line(escalation))
    if final_state["recommendation"] == {}:
        st.info("No recommendation: the case escalated before it.")
        return
    recommendation = Recommendation.model_validate(final_state["recommendation"])
    show_gates(recommendation)
    st.markdown(
        f"The model proposed **{recommendation.llm_proposed_outcome}**; "
        f"the outcome is **{recommendation.outcome}**."
    )
    if recommendation.override_reason is not None:
        st.warning("Python overrode the model: " + recommendation.override_reason)
    st.markdown("**Rationale**")
    st.write(recommendation.rationale)
    show_bullets("Unresolved issues", recommendation.unresolved_issues)
    show_bullets("Limitations", recommendation.limitations)
    show_bullets("Reviewer checklist", recommendation.reviewer_checklist)
    show_bullets("Flagged for human review", review_reasons(final_state))


def show_gates(recommendation: Recommendation) -> None:
    """Show the gates that fired and the outcomes they allow."""
    allowed = []
    for outcome in recommendation.allowed_outcomes:
        allowed.append(str(outcome))
    st.markdown("Allowed outcomes: **" + ", ".join(allowed) + "**")
    if not recommendation.gates_fired:
        st.caption("No gate fired.")
        return
    gates = []
    codes = []
    details = []
    for gate in recommendation.gates_fired:
        gates.append(str(gate.gate_id))
        codes.append(str(gate.reason_code))
        details.append(gate.detail)
    st.dataframe({"gate": gates, "reason": codes, "detail": details}, hide_index=True)


def review_reasons(final_state: dict[str, JsonValue]) -> list[str]:
    """Return the considerations Risk scoring flagged for a human look."""
    reasons: list[str] = []
    if final_state["risk_scoring"] == {}:
        return reasons
    risk = RiskAssessment.model_validate(final_state["risk_scoring"])
    for consideration in risk.considerations:
        if consideration.warrants_human_review:
            reasons.append(f"{consideration.consideration_id}: {consideration.summary}")
    return reasons


# ---------- Risk ----------


def show_risk_tab(
    final_state: dict[str, JsonValue],
    approve_max: int,
    deny_min: int,
    borderline_margin: int,
) -> None:
    """Show the score on its bands, the factors and the considerations."""
    if final_state["risk_scoring"] == {}:
        st.info("No risk score: the case escalated before Risk scoring finished.")
        return
    risk = RiskAssessment.model_validate(final_state["risk_scoring"])
    st.metric("Score", risk.score, help=f"Band {risk.band}, base {risk.base_points}")
    st.vega_lite_chart(score_bar(risk.score, approve_max, deny_min, borderline_margin))
    show_factors(risk)
    show_bullets("Knockouts", hit_lines(risk.knockouts))
    show_bullets("Refer rules", hit_lines(risk.referrals))
    show_bullets("Missing inputs", risk.missing_inputs)
    if risk.explanation is not None:
        st.markdown("**The model's explanation**")
        st.write(risk.explanation)
    lines = []
    for consideration in risk.considerations:
        lines.append(
            f"{consideration.consideration_id} ({consideration.evidence_status}): "
            f"{consideration.summary}"
        )
    show_bullets("Considerations (LLM, does not affect score)", lines)


def show_factors(risk: RiskAssessment) -> None:
    """Show the factor table and each factor's points as a bar chart."""
    ids = []
    rules = []
    points = []
    pointers = []
    for factor in risk.factors:
        ids.append(factor.factor_id)
        rules.append(factor.rule_id)
        points.append(factor.points)
        pointers.append(len(factor.evidence))
    table = {"factor": ids, "rule": rules, "points": points, "pointers": pointers}
    st.dataframe(table, hide_index=True)
    if ids:
        st.bar_chart({"factor": ids, "points": points}, x="factor", y="points")


def hit_lines(hits: list[EligibilityHit]) -> list[str]:
    """Return one line per matched knockout or refer rule."""
    lines = []
    for hit in hits:
        lines.append(f"{hit.rule_id}: {hit.label}")
    return lines


def score_bar(
    score: int, approve_max: int, deny_min: int, borderline_margin: int
) -> dict[str, JsonValue]:
    """Return a Vega-Lite chart: the bands, the borderline margins, and the score."""
    # The approve band ends at approve_max inclusive, so the refer band starts
    # one point later.
    approve_end = approve_max + 1
    margins: list[JsonValue] = [
        {
            "start": approve_end - borderline_margin,
            "end": approve_end + borderline_margin,
        },
        {"start": deny_min - borderline_margin, "end": deny_min + borderline_margin},
    ]
    margin_layer: dict[str, JsonValue] = {
        "data": {"values": margins},
        "mark": {"type": "rect", "color": "#555555", "opacity": 0.3},
        "encoding": {
            "x": {"field": "start", "type": "quantitative"},
            "x2": {"field": "end"},
        },
    }
    score_layer: dict[str, JsonValue] = {
        "data": {"values": [{"score": score}]},
        "mark": {"type": "rule", "strokeWidth": 4, "color": "#111111"},
        "encoding": {"x": {"field": "score", "type": "quantitative"}},
    }
    layers: list[JsonValue] = [
        band_layer(approve_end, deny_min),
        margin_layer,
        score_layer,
    ]
    return {"height": 50, "layer": layers}


def band_layer(approve_end: int, deny_min: int) -> dict[str, JsonValue]:
    """Return the chart layer that colours the approve, refer and deny bands."""
    bands: list[JsonValue] = [
        {"band": "APPROVE", "start": 0, "end": approve_end},
        {"band": "REFER", "start": approve_end, "end": deny_min},
        {"band": "DENY", "start": deny_min, "end": 100},
    ]
    colours: dict[str, JsonValue] = {
        "domain": ["APPROVE", "REFER", "DENY"],
        "range": ["#3c8d5a", "#e0a526", "#c0392b"],
    }
    return {
        "data": {"values": bands},
        "mark": {"type": "rect", "opacity": 0.6},
        "encoding": {
            "x": {
                "field": "start",
                "type": "quantitative",
                "scale": {"domain": [0, 100]},
                "title": "score (0 to 100); grey: too close to a band edge",
            },
            "x2": {"field": "end"},
            "color": {"field": "band", "type": "nominal", "scale": colours},
        },
    }


# ---------- Application & Facts ----------


def show_application_tab(final_state: dict[str, JsonValue]) -> None:
    """Show the cleaned application, the facts, the statement, issues and questions."""
    if final_state["intake"] == {}:
        st.info("Intake has no result for this case.")
        return
    intake = IntakeResult.model_validate(final_state["intake"])
    if intake.application is not None:
        st.markdown("**Normalized application**")
        st.json(intake.application.model_dump(mode="json"), expanded=1)
    show_facts(final_state)
    show_statement(final_state, intake)
    show_issues(final_state, intake)
    show_bullets("Clarification questions", intake.clarification_questions)


def show_facts(final_state: dict[str, JsonValue]) -> None:
    """Show every fact: where it came from, its value and its evidence status."""
    intake = as_object(final_state[AgentName.INTAKE])
    enrichment = as_object(final_state[AgentName.ENRICHMENT])
    table: dict[str, list[str]] = {
        "fact": [],
        "name = value": [],
        "from": [],
        "status": [],
    }
    add_fact_rows(table, rule_items(AgentName.INTAKE, intake), "form")
    add_fact_rows(table, model_items(AgentName.INTAKE, intake), "statement (LLM)")
    add_fact_rows(table, rule_items(AgentName.ENRICHMENT, enrichment), "records")
    st.markdown("**Facts**")
    st.dataframe(table, hide_index=True)


def add_fact_rows(
    table: dict[str, list[str]], items: list[ClaimItem], source: str
) -> None:
    """Add the facts among the claim items to the facts table."""
    for item in items:
        if item.tag != "fact":
            continue
        table["fact"].append(item.item_id)
        table["name = value"].append(item.text)
        table["from"].append(source)
        table["status"].append(str(item.evidence_status))


def show_statement(final_state: dict[str, JsonValue], intake: IntakeResult) -> None:
    """Show the applicant's statement with every quote the model used marked."""
    if intake.application is None or intake.application.applicant_statement is None:
        return
    statement = intake.application.applicant_statement
    quotes = []
    for item in model_items(AgentName.INTAKE, as_object(final_state["intake"])):
        for ref in item.evidence:
            if ref.quote is not None and ref.quote in statement:
                quotes.append(ref.quote)
    text = html.escape(statement)
    for quote in quotes:
        escaped = html.escape(quote)
        text = text.replace(escaped, "<mark>" + escaped + "</mark>")
    st.markdown("**The applicant's statement** (quotes the model used are marked)")
    # The statement is escaped above, so the applicant cannot add HTML.
    st.html(f"<blockquote>{text}</blockquote>")


def show_issues(final_state: dict[str, JsonValue], intake: IntakeResult) -> None:
    """Show the issues grouped by kind, then the conflicts and data gaps."""
    groups: dict[str, list[str]] = {}
    for issue in intake.issues:
        kind = str(issue.issue_type)
        if kind not in groups:
            groups[kind] = []
        where = ""
        if issue.field_path is not None:
            where = f" `{issue.field_path}`"
        groups[kind].append(
            f"{issue.issue_id} ({issue.severity}){where}: {issue.message}"
        )
    for kind in groups:
        show_bullets(f"Issues: {kind}", groups[kind])
    if final_state["enrichment"] == {}:
        return
    enrichment = EnrichmentResult.model_validate(final_state["enrichment"])
    conflicts = []
    for conflict in enrichment.conflicts:
        conflicts.append(
            f"{conflict.conflict_id} ({conflict.severity}): {conflict.description}"
        )
    show_bullets("Conflicts", conflicts)
    gaps = []
    for gap in enrichment.data_gaps:
        gaps.append(f"{gap.gap_id} ({gap.severity}): {gap.reason}")
    show_bullets("Data gaps", gaps)


# ---------- Cost ----------


def show_cost_tab(case: CaseRecord, events: list[CaseEvent]) -> None:
    """Show each agent's attempts, time, tokens and cost, and the retry overhead."""
    if case.llm_mode == "fake":
        st.info("Offline replay: no model was called, so nothing here was billed.")
    rows = trace_rows(events)
    table: dict[str, list[str]] = {
        "agent": [],
        "attempts": [],
        "seconds": [],
        "model": [],
        "in tokens": [],
        "out tokens": [],
        "cost $": [],
    }
    for agent in agent_progress(rows, True):
        table["agent"].append(agent_title(agent.agent))
        table["attempts"].append(str(agent.attempts))
        table["seconds"].append(f"{agent.duration_ms / 1000:.1f}")
        table["model"].append(str(agent.deployment))
        table["in tokens"].append(str(agent.input_tokens))
        table["out tokens"].append(str(agent.output_tokens))
        table["cost $"].append(f"{agent.cost_usd:.4f}")
    st.dataframe(table, hide_index=True)
    measured = case_cost_row(case, rows)
    columns = st.columns(3)
    columns[0].metric("Retries", measured.retries)
    columns[1].metric("Retry overhead", f"{measured.retry_overhead_ms / 1000:.1f} s")
    columns[2].metric("Retry cost", f"${measured.retry_cost_usd:.4f}")
    note = unknown_tokens_note([measured])
    if note is not None:
        st.caption(note)
