"""Case Detail tabs that follow the pipeline: Evidence, Pipeline Trace, Full Trace.

Pipeline Trace is the short view: one box per agent and what each one received
and produced. Full Trace and Evidence go down to the claims, their pointers and
the raw records (PRD H.4). LangSmith holds the rest.
"""

import streamlit as st
from pydantic import JsonValue

from src.config import Settings
from src.schemas.case import CaseRecord
from src.schemas.common import AgentName
from src.schemas.evidence import EvidenceStatus
from src.schemas.evidence_view import ClaimItem
from src.schemas.recommendation import Recommendation
from src.schemas.trace import CaseEvent, EventType, TraceRow
from src.service.case_service import trace_rows
from src.service.evidence_view import (
    as_object,
    key_factor_chain,
    model_items,
    rejected_items,
    rule_items,
)
from src.service.progress import agent_progress, counted
from src.ui.widgets import (
    agent_title,
    decision_parts,
    pick_pointer,
    show_record,
    show_strip,
    text_or_dash,
)

STEPS = ["Python", "Claude", "Check"]

# What each agent's three steps do, and where the code is.
STEP_NOTES = {
    AgentName.INTAKE: [
        "run_intake_rules() in src/rules/intake_rules.py: checks and cleans the "
        "form, and turns its answers into facts.",
        "intake_agent() in src/agents/intake.py: Claude reads the statement for "
        "facts and issues, each with a quote.",
        "Keeps a model item only when its quote is in the statement word for word.",
    ],
    AgentName.ENRICHMENT: [
        "run_enrichment_rules() in src/rules/enrichment_rules.py: looks up the "
        "records, copies them, makes record facts and finds conflicts.",
        "enrichment_agent() in src/agents/enrichment.py: Claude writes findings "
        "about the records, citing their fields.",
        "check_refs() in src/evidence/validator.py: every pointer must exist and "
        "belong to this applicant.",
    ],
    AgentName.RISK_SCORING: [
        "score_facts() in src/rules/scoring.py: the policy's rules score the "
        "verified facts. The model cannot change the score.",
        "risk_scoring_agent() in src/agents/risk_scoring.py: Claude explains the "
        "score and adds considerations.",
        "check_refs() in src/evidence/validator.py: the same pointer check.",
    ],
    AgentName.RECOMMENDATION: [
        "evaluate_gates() in src/rules/decision_gates.py: decides which outcomes "
        "are allowed before the model drafts anything.",
        "recommendation_agent() in src/agents/recommendation.py: Claude drafts "
        "the recommendation inside the allowed outcomes.",
        "accept_draft() in src/agents/recommendation.py: the outcome must be "
        "allowed and every citation must resolve; it can only move towards REFER.",
    ],
}


# ---------- Pipeline Trace ----------


def show_pipeline_trace_tab(
    case: CaseRecord, events: list[CaseEvent], settings: Settings
) -> None:
    """Show the strip, then the chosen agent's input and output."""
    finished = case.final_state is not None
    decision = decision_parts(case.final_state)
    show_strip(events, finished, settings.max_attempts, case.application_id, decision)
    agent = st.pills(
        "Agent",
        list(AgentName),
        format_func=agent_title,
        default=AgentName.INTAKE,
        key="trace_agent",
    )
    if agent is None:
        agent = AgentName.INTAKE
    rows = trace_rows(events)
    show_call_line(rows, agent, finished, settings.max_attempts)
    show_agent_io(events, agent)
    with st.expander("Attempt table"):
        st.dataframe(attempt_table(rows), hide_index=True, alt="Every agent attempt")
    if case.langsmith_run_id is not None:
        st.caption(
            f"LangSmith root run {case.langsmith_run_id} "
            f"in project {settings.langsmith_project}"
        )


def show_call_line(
    rows: list[TraceRow], agent: AgentName, finished: bool, max_attempts: int
) -> None:
    """Show one line of the agent's call details, and its attempts if it retried."""
    progress = agent_progress(rows, finished, max_attempts)
    for entry in progress:
        if entry.agent != agent:
            continue
        if entry.attempts == 0:
            st.caption(f"{agent_title(agent)} made no attempt ({entry.status}).")
            return
        if entry.status == "failed":
            # A timed-out call's tokens are unknown, so no token or cost figure
            # is shown; the attempt badges below say how each attempt ended.
            st.markdown(
                f"**{agent_title(agent)}** · failed after "
                f"{entry.attempts}/{max_attempts} attempts · last on {entry.deployment}"
            )
            continue
        st.markdown(
            f"**{agent_title(agent)}** · {entry.deployment} · "
            f"{entry.duration_ms / 1000:.1f} s · {entry.input_tokens:,} in / "
            f"{entry.output_tokens:,} out · ${entry.cost_usd:.4f} · "
            f"attempt {entry.attempts}/{max_attempts}"
        )
    if retried(rows, agent):
        chips = []
        for row in rows:
            if row.agent == agent:
                chips.append(attempt_chip(row))
        st.markdown("  ".join(chips))


def retried(rows: list[TraceRow], agent: AgentName) -> bool:
    """Tell whether an agent made more than one attempt."""
    count = 0
    for row in rows:
        if row.agent == agent and row.attempt is not None:
            count = count + 1
    return count > 1


def attempt_chip(row: TraceRow) -> str:
    """Return one attempt as a badge: number, model, and the error if it failed."""
    if row.status == "failed":
        return (
            f":red-badge[attempt {row.attempt} · {row.deployment} · {row.error_type}]"
        )
    return f":green-badge[attempt {row.attempt} · {row.deployment} · {row.status}]"


def show_agent_io(events: list[CaseEvent], agent: AgentName) -> None:
    """Show what the agent's latest attempt received and what it produced."""
    received = None
    produced = None
    for event in events:
        if event.agent != agent:
            continue
        if event.type == EventType.ATTEMPT_STARTED:
            received = event.payload["received"]
        if event.type == EventType.ATTEMPT_SUCCEEDED:
            produced = event.payload["produced"]
    columns = st.columns(2)
    with columns[0]:
        st.markdown("**Input**")
        if received is None:
            st.caption("Not run: the case escalated before this agent.")
        else:
            st.json(received, expanded=1)
    with columns[1]:
        st.markdown("**Output**")
        if produced is None:
            st.caption("No output: the agent failed or did not run.")
        else:
            st.json(produced, expanded=2)


def attempt_table(rows: list[TraceRow]) -> dict[str, list[str]]:
    """Return the trace rows as table columns, as show_trace.py prints them."""
    table: dict[str, list[str]] = {
        "agent": [],
        "attempt": [],
        "status": [],
        "started (UTC)": [],
        "seconds": [],
        "model": [],
        "in tokens": [],
        "out tokens": [],
        "cost $": [],
        "error": [],
    }
    for row in rows:
        table["agent"].append(str(row.agent))
        table["attempt"].append(text_or_dash(row.attempt))
        table["status"].append(row.status)
        table["started (UTC)"].append(f"{row.started_at:%H:%M:%S.%f}"[:-3])
        seconds = "—"
        if row.duration_ms is not None:
            seconds = f"{row.duration_ms / 1000:.1f}"
        table["seconds"].append(seconds)
        table["model"].append(text_or_dash(row.deployment))
        table["in tokens"].append(text_or_dash(row.input_tokens))
        table["out tokens"].append(text_or_dash(row.output_tokens))
        table["cost $"].append(text_or_dash(row.cost_usd))
        table["error"].append(text_or_dash(row.error_type))
    return table


# ---------- claims, shared by Evidence and Full Trace ----------


def pick_claim(items: list[ClaimItem], key: str) -> ClaimItem:
    """Let the reader pick one claim; return it."""
    labels = []
    for item in items:
        labels.append(f"{item.item_id} · {item.tag}")
    chosen = st.radio("Claims", labels, key=key)
    if chosen is None:
        return items[0]
    return items[labels.index(chosen)]


def show_claim(final_state: dict[str, JsonValue], claim: ClaimItem, key: str) -> None:
    """Show a claim, its pointers with the values they find, and the cited record."""
    heading = f"**{claim.item_id}** · {claim.tag}"
    # Only facts and model claims have an evidence status; others show none.
    if claim.evidence_status is not None:
        heading = heading + f" · {claim.evidence_status}"
    st.markdown(heading)
    st.write(claim.text)
    ref = pick_pointer(final_state, claim.evidence, key)
    if ref is not None:
        show_record(final_state, ref)


# ---------- Evidence ----------


def show_evidence_tab(final_state: dict[str, JsonValue]) -> None:
    """Follow a key factor down to the record fields behind it (PRD H.4)."""
    if final_state["recommendation"] == {}:
        st.info(
            "No recommendation, so no key factors to follow. "
            "The Full Trace tab shows every claim's evidence."
        )
    else:
        show_key_factor(final_state)
    show_rejected(final_state)


def show_key_factor(final_state: dict[str, JsonValue]) -> None:
    """Show the chosen key factor's chain as a diagram, then its evidence."""
    recommendation = Recommendation.model_validate(final_state["recommendation"])
    if not recommendation.key_factors:
        st.info("The recommendation named no key factors.")
        return
    factor = st.pills(
        "Key factor",
        recommendation.key_factors,
        default=recommendation.key_factors[0],
        key="evidence_factor",
    )
    if factor is None:
        factor = recommendation.key_factors[0]
    chain = key_factor_chain(final_state, factor)
    st.graphviz_chart(
        lineage_dot(str(recommendation.outcome), chain),
        alt=f"From the recommendation through {factor} to the records it cites",
    )
    claim = pick_claim(chain, key=f"evidence_claim_{factor}")
    show_claim(final_state, claim, key=f"evidence_pointer_{factor}_{claim.item_id}")


def show_rejected(final_state: dict[str, JsonValue]) -> None:
    """Show the model claims that were rejected or could not be verified, and why."""
    lines = rejected_items(final_state)
    for agent in AgentName:
        for item in model_items(agent, as_object(final_state[agent])):
            if item.evidence_status == EvidenceStatus.UNVERIFIED:
                lines.append(f"{agent}: {item.item_id} is UNVERIFIED: {item.text}")
    st.markdown("**Rejected or unverified model claims**")
    if not lines:
        st.caption("None: every model claim passed its checks.")
    for line in lines:
        st.markdown(f"- {line}")


def lineage_dot(outcome: str, chain: list[ClaimItem]) -> str:
    """Return a Graphviz diagram: recommendation → key factor → facts → records."""
    lines = [
        "digraph {",
        "rankdir=LR;",
        'node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=11];',
        f'"recommendation" [label="Recommendation\\n{dot_text(outcome)}", '
        'fillcolor="#fff3cd"];',
    ]
    leaves = chain[1:]
    if not leaves:
        leaves = chain
    for item in chain:
        lines.append(
            f'"{dot_text(item.item_id)}" [label="{dot_text(item.item_id)}\\n'
            f'{dot_text(item.tag)}", fillcolor="#e8f0fe"];'
        )
    lines.append(f'"recommendation" -> "{dot_text(chain[0].item_id)}";')
    for fact in chain[1:]:
        lines.append(f'"{dot_text(chain[0].item_id)}" -> "{dot_text(fact.item_id)}";')
    for leaf in leaves:
        for ref in leaf.evidence:
            record = dot_text(ref.source_id)
            lines.append(f'"{record}" [fillcolor="#eceef2"];')
            lines.append(
                f'"{dot_text(leaf.item_id)}" -> "{record}" '
                f'[label="{dot_text(ref.field_path)}", fontsize=9];'
            )
    lines.append("}")
    return "\n".join(lines)


def dot_text(text: str) -> str:
    """Return text that is safe inside a double-quoted Graphviz label.

    A line break becomes Graphviz's own line-break code, which starts a new
    line inside a box.
    """
    safe = text.replace("\\", "\\\\").replace('"', '\\"')
    return safe.replace("\n", "\\n")


# ---------- Full Trace ----------


def show_full_trace_tab(final_state: dict[str, JsonValue]) -> None:
    """Show every step of every agent, then the chosen step's claims and evidence."""
    st.graphviz_chart(
        full_trace_dot(final_state),
        alt="Each agent's Python step, Claude step and check, in pipeline order",
    )
    agent = st.pills(
        "Agent",
        list(AgentName),
        format_func=agent_title,
        # Enrichment's findings are the claims most worth following first.
        default=AgentName.ENRICHMENT,
        key="full_agent",
    )
    if agent is None:
        agent = AgentName.ENRICHMENT
    step = st.segmented_control("Step", STEPS, default="Claude", key="full_step")
    if step is None:
        step = "Claude"
    st.caption(STEP_NOTES[agent][STEPS.index(step)])
    slot = as_object(final_state[agent])
    if slot == {}:
        st.info("This agent has no result: it failed or was skipped.")
        return
    if step == "Check":
        show_check(slot)
        return
    items = model_items(agent, slot)
    if step == "Python":
        items = rule_items(agent, slot)
    if not items:
        st.caption("This step made no claims that cite fields.")
        return
    claim = pick_claim(items, key=f"full_claim_{agent}_{step}")
    show_claim(final_state, claim, key=f"full_pointer_{agent}_{claim.item_id}")


def show_check(slot: dict[str, JsonValue]) -> None:
    """Show what the check after the model kept and what it rejected, with reasons."""
    rejected = slot["rejected_llm_items"]
    if not isinstance(rejected, list):
        raise ValueError("rejected_llm_items is not a list")
    st.markdown(f"**{len(rejected)} model items rejected**")
    for line in rejected:
        st.markdown(f"- {line}")
    if "override_reason" in slot and slot["override_reason"] is not None:
        st.warning(f"Python overrode the model: {slot['override_reason']}")


def full_trace_dot(final_state: dict[str, JsonValue]) -> str:
    """Return a Graphviz diagram of every step: Python, Claude, then the check."""
    lines = [
        "digraph {",
        "rankdir=TB;",
        'node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=11];',
        '"application" [label="Application", fillcolor="#eceef2"];',
    ]
    previous = "application"
    above = "application"
    for agent in AgentName:
        labels = step_labels(agent, as_object(final_state[agent]))
        lines.append(f'subgraph "cluster_{agent}" {{ label="{agent_title(agent)}";')
        colours = ["#e8f0fe", "#fff0e3", "#e8f0fe"]
        for index in range(3):
            node = f"{agent}_{index}"
            lines.append(
                f'"{node}" [label="{dot_text(labels[index])}", '
                f'fillcolor="{colours[index]}"];'
            )
        # rank=same puts the agent's three steps on one row.
        lines.append(f'{{rank=same; "{agent}_0"; "{agent}_1"; "{agent}_2";}}')
        lines.append(f'"{agent}_0" -> "{agent}_1" -> "{agent}_2";')
        lines.append("}")
        # The hidden edge stacks each agent's Python step under the last one's,
        # so the rows line up; the real hand-over edge does not move them.
        lines.append(f'"{above}" -> "{agent}_0" [style=invis];')
        lines.append(f'"{previous}" -> "{agent}_0" [constraint=false];')
        above = f"{agent}_0"
        previous = f"{agent}_2"
    outcome = "no decision"
    parts = decision_parts(final_state)
    if parts:
        outcome = parts[0] + "\\n" + dot_text(parts[1])
    lines.append(f'"decision" [label="{outcome}", fillcolor="#fff3cd"];')
    lines.append(f'"{previous}" -> "decision";')
    lines.append("}")
    return "\n".join(lines)


def step_labels(agent: AgentName, slot: dict[str, JsonValue]) -> list[str]:
    """Return the three step boxes' labels for one agent: Python, Claude, Check."""
    if slot == {}:
        return ["Python\nno result", "Claude\nno result", "Check\nno result"]
    python = "Python\n" + counted(len(rule_items(agent, slot)), "claim")
    if agent == AgentName.RECOMMENDATION:
        recommendation = Recommendation.model_validate(slot)
        gates = []
        for gate in recommendation.gates_fired:
            gates.append(str(gate.gate_id))
        fired = "none"
        if gates:
            fired = ", ".join(gates)
        python = "Python\ngates: " + fired
    claude = "Claude\n" + counted(len(model_items(agent, slot)), "claim")
    rejected = slot["rejected_llm_items"]
    count = 0
    if isinstance(rejected, list):
        count = len(rejected)
    return [python, claude, f"Check\n{count} rejected"]
