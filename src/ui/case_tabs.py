"""Case Detail tabs: Decision, Risk, Application & Facts and Cost (PRD L)."""

import html
import re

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
from src.ui.widgets import agent_title, show_outcome_banner, text_or_dash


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
    st.dataframe(
        {"gate": gates, "reason": codes, "detail": details},
        hide_index=True,
        alt="Decision gates that fired, and why",
    )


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
    score_min: int,
    score_max: int,
    approve_max: int,
    deny_min: int,
    borderline_margin: int,
) -> None:
    """Show the score on its bands, the factors and the considerations.

    The score range and the bands come from the policy's [score] and [bands]
    sections, passed as numbers because the UI may not import src/rules/ (P.3).
    """
    if final_state["risk_scoring"] == {}:
        st.info("No risk score: the case escalated before Risk scoring finished.")
        return
    risk = RiskAssessment.model_validate(final_state["risk_scoring"])
    st.metric("Score", risk.score, help=f"Band {risk.band}, base {risk.base_points}")
    st.echarts_chart(
        score_bar(
            risk.score, score_min, score_max, approve_max, deny_min, borderline_margin
        ),
        height=140,
        alt=f"Score {risk.score} of {score_max}, in the {risk.band} band",
    )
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
    st.dataframe(table, hide_index=True, alt="Scored risk factors and their points")
    if ids:
        st.echarts_chart(
            factor_chart(risk),
            height=280,
            alt=f"Factor points on top of base {risk.base_points} give {risk.score}",
        )


def hit_lines(hits: list[EligibilityHit]) -> list[str]:
    """Return one line per matched knockout or refer rule."""
    lines = []
    for hit in hits:
        lines.append(f"{hit.rule_id}: {hit.label}")
    return lines


def score_bar(
    score: int,
    score_min: int,
    score_max: int,
    approve_max: int,
    deny_min: int,
    borderline_margin: int,
) -> dict[str, JsonValue]:
    """Return an ECharts chart: the three bands, the borderline margins and the score.

    The bands are one stacked bar over the policy's score range. The first band
    also carries the score line and the grey margins, because ECharts draws
    marks on a series.
    """
    # The approve band ends at approve_max inclusive, so the refer band starts
    # one point later.
    approve_end = approve_max + 1
    # Gate G5 counts as borderline only the scores inside the approve and deny
    # bands next to the refer band, so each margin lies inside its band.
    margins: list[JsonValue] = [
        [
            {"xAxis": approve_end - borderline_margin},
            {"xAxis": approve_end},
        ],
        [
            {"xAxis": deny_min},
            {"xAxis": deny_min + borderline_margin},
        ],
    ]
    first_band = band_series("APPROVE", approve_end, "#3c8d5a")
    first_band["markLine"] = {
        "symbol": "none",
        "data": [{"xAxis": score}],
        "lineStyle": {"color": "#111111", "width": 3, "type": "solid"},
        "label": {"formatter": f"score {score}"},
    }
    first_band["markArea"] = {
        "itemStyle": {"color": "rgba(0, 0, 0, 0.3)"},
        "data": margins,
    }
    series: list[JsonValue] = [
        first_band,
        band_series("REFER", deny_min - approve_end, "#e0a526"),
        band_series("DENY", score_max - deny_min, "#c0392b"),
    ]
    return {
        "legend": {"top": 0},
        "grid": {"left": 16, "right": 24, "top": 36, "bottom": 28},
        # A stacked bar starts at 0, so the axis minimum hides any part of the
        # approve band below the policy's lowest score.
        "xAxis": {"type": "value", "min": score_min, "max": score_max},
        "yAxis": {"type": "category", "data": ["score"], "show": False},
        "series": series,
    }


def band_series(name: str, width: int, colour: str) -> dict[str, JsonValue]:
    """Return one band of the score bar: a stacked bar segment of the given width."""
    return {
        "type": "bar",
        "name": name,
        "stack": "bands",
        "data": [width],
        "barWidth": 28,
        "itemStyle": {"color": colour, "opacity": 0.75},
    }


def factor_chart(risk: RiskAssessment) -> dict[str, JsonValue]:
    """Return an ECharts bar chart of each factor's points, labelled with the points."""
    ids: list[JsonValue] = []
    points: list[JsonValue] = []
    for factor in risk.factors:
        ids.append(factor.factor_id)
        points.append(factor.points)
    return {
        "tooltip": {"trigger": "axis"},
        "xAxis": {"type": "category", "data": ids},
        "yAxis": {"type": "value", "name": "points"},
        "series": [
            {"type": "bar", "data": points, "label": {"show": True, "position": "top"}}
        ],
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
    st.dataframe(
        table, hide_index=True, alt="Every fact, where it came from, its status"
    )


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
        table["status"].append(text_or_dash(item.evidence_status))


def show_statement(final_state: dict[str, JsonValue], intake: IntakeResult) -> None:
    """Show the applicant's statement with every quote the model used marked."""
    if intake.application is None or intake.application.applicant_statement is None:
        return
    statement = intake.application.applicant_statement
    quotes = []
    for item in model_items(AgentName.INTAKE, as_object(final_state["intake"])):
        for ref in item.evidence:
            if ref.quote is not None:
                quotes.append(ref.quote)
    text = marked_statement(statement, quotes)
    st.markdown("**The applicant's statement** (quotes the model used are marked)")
    # marked_statement escapes the statement, so the applicant cannot add HTML.
    st.html(f"<blockquote>{text}</blockquote>")


def marked_statement(statement: str, quotes: list[str]) -> str:
    """Return the statement as HTML, with every place a quote matches marked.

    A quote matches as Python's evidence check compares text: ignoring case and
    how many spaces or line breaks sit between words. Matches that overlap are
    joined, so each part of the statement is marked once.
    """
    spans = []
    for quote in quotes:
        for span in quote_spans(statement, quote):
            spans.append(span)
    return html_with_marks(statement, merged_spans(spans))


def quote_spans(statement: str, quote: str) -> list[list[int]]:
    """Return the [start, end] of each place in the statement the quote matches."""
    words = quote.split()
    if not words:
        return []
    escaped_words = []
    for word in words:
        # Escaped, so a "$" or "(" in the quote is matched as written.
        escaped_words.append(re.escape(word))
    # Any run of spaces and line breaks between two words counts as one gap.
    pattern = r"\s+".join(escaped_words)
    spans = []
    for match in re.finditer(pattern, statement, re.IGNORECASE):
        spans.append([match.start(), match.end()])
    return spans


def merged_spans(spans: list[list[int]]) -> list[list[int]]:
    """Return the spans in order, with overlapping or touching ones joined."""
    merged: list[list[int]] = []
    for span in sorted(spans):
        if merged and span[0] <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], span[1])
        else:
            merged.append([span[0], span[1]])
    return merged


def html_with_marks(text: str, spans: list[list[int]]) -> str:
    """Return the text escaped as HTML, with each span wrapped in <mark>."""
    parts = []
    start = 0
    for span in spans:
        parts.append(html.escape(text[start : span[0]]))
        parts.append("<mark>" + html.escape(text[span[0] : span[1]]) + "</mark>")
        start = span[1]
    parts.append(html.escape(text[start:]))
    return "".join(parts)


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


def show_cost_tab(case: CaseRecord, events: list[CaseEvent], max_attempts: int) -> None:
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
    for agent in agent_progress(rows, True, max_attempts):
        table["agent"].append(agent_title(agent.agent))
        table["attempts"].append(str(agent.attempts))
        table["seconds"].append(f"{agent.duration_ms / 1000:.1f}")
        table["model"].append(text_or_dash(agent.deployment))
        table["in tokens"].append(str(agent.input_tokens))
        table["out tokens"].append(str(agent.output_tokens))
        table["cost $"].append(f"{agent.cost_usd:.4f}")
    st.dataframe(
        table, hide_index=True, alt="Each agent's attempts, time, tokens and cost"
    )
    measured = case_cost_row(case, rows)
    columns = st.columns(3)
    columns[0].metric("Retries", measured.retries)
    columns[1].metric("Retry overhead", f"{measured.retry_overhead_ms / 1000:.1f} s")
    columns[2].metric("Retry cost", f"${measured.retry_cost_usd:.4f}")
    note = unknown_tokens_note([measured])
    if note is not None:
        st.caption(note)
