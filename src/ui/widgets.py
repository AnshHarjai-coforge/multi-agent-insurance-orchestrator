"""Pieces more than one page shows (PRD L).

The outcome banner, the pipeline strip, the event feed, the pointer picker and
the record viewer with its cited lines marked.
"""

import html

import streamlit as st
from pydantic import JsonValue

from src.schemas.case import SystemDecision
from src.schemas.common import AgentName
from src.schemas.evidence import EvidenceRef
from src.schemas.progress import AgentProgress
from src.schemas.trace import CaseEvent
from src.service.case_service import trace_rows
from src.service.evidence_view import cited_value, find_record, record_lines
from src.service.progress import agent_key_results, agent_progress

AGENT_TITLES = {
    AgentName.INTAKE: "Intake",
    AgentName.ENRICHMENT: "Enrichment",
    AgentName.RISK_SCORING: "Risk scoring",
    AgentName.RECOMMENDATION: "Recommendation",
}


def agent_title(agent: AgentName) -> str:
    """Return an agent's name as the page shows it, for example "Risk scoring"."""
    return AGENT_TITLES[agent]


def show_outcome_banner(outcome: str, reasons: list[str]) -> None:
    """Show a decision in colour and in words: APPROVE green, DENY red, REFER amber."""
    text = f"Outcome: **{outcome}**"
    if reasons:
        text = text + " · " + ", ".join(reasons)
    if outcome == "APPROVE":
        st.success(text)
    elif outcome == "DENY":
        st.error(text)
    else:
        st.warning(text)


def decision_parts(final_state: dict[str, JsonValue] | None) -> list[str]:
    """Return a decided case's outcome and its reason codes as two texts.

    Empty for a case with no decision, so the strip shows its last box waiting.
    """
    if final_state is None:
        return []
    decision = SystemDecision.model_validate(final_state["system_decision"])
    reasons = []
    for code in decision.reason_codes:
        reasons.append(str(code))
    return [str(decision.outcome), ", ".join(reasons)]


def mode_label(llm_mode: str) -> str:
    """Return the LLM mode in words: "live" for Foundry, "offline replay" for fake."""
    if llm_mode == "fake":
        return "offline replay"
    return "live"


def text_or_dash(value: object) -> str:
    """Return a value as table text, or a dash when it is missing (None)."""
    if value is None:
        return "—"
    return str(value)


def as_table(lines: list[list[str]]) -> dict[str, list[str]]:
    """Return a report table (a heading line, then rows) as columns for st.dataframe."""
    columns: dict[str, list[str]] = {}
    for heading in lines[0]:
        columns[heading] = []
    for line in lines[1:]:
        for index in range(len(lines[0])):
            columns[lines[0][index]].append(line[index])
    return columns


# ---------- the pipeline strip ----------


def show_strip(
    events: list[CaseEvent],
    finished: bool,
    max_attempts: int,
    application_id: str,
    decision: list[str],
) -> None:
    """Show the six boxes: the application, the four agents and the decision.

    Args:
        events: the case's events so far; the strip is drawn from them alone,
            so it looks the same during a run and afterwards.
        finished: True once the case is decided.
        max_attempts: the attempts each agent may make, for "attempt n/3".
        application_id: shown in the first box.
        decision: the outcome and its reason, or empty while the case runs.
    """
    progress = agent_progress(trace_rows(events), finished, max_attempts)
    results = agent_key_results(events)
    columns = st.columns(6)
    with columns[0]:
        show_box("Application", application_id, "submitted", ":gray-badge[input]")
    for index in range(len(progress)):
        agent = progress[index]
        with columns[index + 1]:
            show_box(
                agent_title(agent.agent),
                agent_time(agent),
                results[agent.agent],
                status_badge(agent, max_attempts),
            )
    with columns[5]:
        if decision:
            # Spaces let a long code such as MATERIAL_CONFLICT wrap in the box.
            reasons = decision[1].replace("_", " ")
            show_box("Decision", decision[0], reasons, ":orange-badge[decided]")
        else:
            show_box("Decision", "…", "waiting", ":gray-badge[pending]")


def show_box(name: str, big: str, line: str, badge: str) -> None:
    """Show one box of the strip: a name, a large value, one line and a badge."""
    # height="stretch" gives the six boxes of the row the same height.
    with st.container(border=True, height="stretch"):
        st.caption(name.upper())
        st.markdown(f"### {big}")
        st.markdown(line)
        st.markdown(badge)


def agent_time(agent: AgentProgress) -> str:
    """Return an agent's time in seconds, or a dash before it ran."""
    if agent.attempts == 0:
        return "—"
    return f"{agent.duration_ms / 1000:.1f} s"


def status_badge(agent: AgentProgress, max_attempts: int) -> str:
    """Return an agent's status as a coloured badge with words (FR-3)."""
    attempt = f"{agent.attempts}/{max_attempts}"
    if agent.status == "running":
        return f":blue-badge[running {attempt}]"
    if agent.status == "retrying":
        return f":orange-badge[retrying {attempt}]"
    if agent.status == "succeeded" and agent.attempts > 1:
        return f":green-badge[done on {attempt}]"
    if agent.status == "succeeded":
        return ":green-badge[done]"
    if agent.status == "failed":
        return f":red-badge[failed {attempt}]"
    return f":gray-badge[{agent.status}]"


def event_lines(events: list[CaseEvent]) -> str:
    """Return the event feed: one line per event, oldest first."""
    lines = []
    for event in events:
        line = f"{event.seq:>3}  {event.ts:%H:%M:%S}  {event.type}"
        if event.agent is not None:
            line = line + f"  {event.agent}"
        if event.attempt is not None:
            line = line + f"  attempt {event.attempt}"
        if "error_type" in event.payload:
            line = line + f"  ({event.payload['error_type']})"
        lines.append(line)
    return "\n".join(lines)


# ---------- evidence: pointers and records ----------


def pick_pointer(
    final_state: dict[str, JsonValue], evidence: list[EvidenceRef], key: str
) -> EvidenceRef | None:
    """Let the reader pick one of a claim's pointers; return it, or None if none."""
    if not evidence:
        st.caption("No evidence pointers: nothing to cite.")
        return None
    labels = []
    for ref in evidence:
        value = cited_value(final_state, ref)
        labels.append(f"{ref.source_id}  {ref.field_path}  →  {value}")
    chosen = st.radio("Evidence pointers", labels, key=key)
    if chosen is None:
        return evidence[0]
    # Two equal labels name the same pointer, so the first match is right.
    return evidence[labels.index(chosen)]


def show_record(final_state: dict[str, JsonValue], ref: EvidenceRef) -> None:
    """Show the cited record as JSON with the cited lines marked (PRD H.4).

    A quote is marked word for word inside its line.
    """
    record = find_record(final_state, ref.source_id)
    if record is None:
        st.info(f"{ref.source_id} is not in this case.")
        return
    parts = []
    for line in record_lines(record, ref.field_path):
        if not line.cited:
            parts.append(html.escape(line.text))
        elif ref.quote is not None and ref.quote in line.text:
            start = line.text.index(ref.quote)
            end = start + len(ref.quote)
            parts.append(
                html.escape(line.text[:start])
                + "<mark>"
                + html.escape(ref.quote)
                + "</mark>"
                + html.escape(line.text[end:])
            )
        else:
            parts.append("<mark>" + html.escape(line.text) + "</mark>")
    st.caption(f"Record {ref.source_id}, as copied at decision time")
    # Every record value is escaped above, so a record cannot add its own HTML.
    st.html(
        '<pre style="font-size: 13px; line-height: 1.5; padding: 10px; '
        "background: #f8f9fb; border: 1px solid #e0e3ea; border-radius: 8px; "
        'overflow-x: auto">' + "\n".join(parts) + "</pre>"
    )
