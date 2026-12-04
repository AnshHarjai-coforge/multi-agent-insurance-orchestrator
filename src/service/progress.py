"""Each agent's progress and key result, for the app's pipeline strip (PRD L, FR-3).

Everything comes from the trace rows and the agents' result slots, so the strip
agrees with the trace table and the case's final state.
"""

from pydantic import JsonValue

from src.schemas.case import Escalation
from src.schemas.common import AgentName
from src.schemas.enrichment import EnrichmentResult
from src.schemas.intake import IntakeResult
from src.schemas.progress import AgentProgress
from src.schemas.recommendation import Recommendation
from src.schemas.risk import RiskAssessment
from src.schemas.trace import CaseEvent, EventType, TraceRow


def agent_progress(
    rows: list[TraceRow], finished: bool, max_attempts: int
) -> list[AgentProgress]:
    """Return the progress of the four agents, in pipeline order.

    Args:
        rows: the case's trace rows so far (trace_rows of its events).
        finished: True once the case is decided. While it runs, a failed
            attempt may still be retried; once decided, it failed for good.
        max_attempts: the attempts each agent may make; after the last one
            no retry comes.
    """
    progress = []
    for agent in AgentName:
        agent_rows = []
        for row in rows:
            if row.agent == agent:
                agent_rows.append(row)
        progress.append(one_agent_progress(agent, agent_rows, finished, max_attempts))
    return progress


def one_agent_progress(
    agent: AgentName, rows: list[TraceRow], finished: bool, max_attempts: int
) -> AgentProgress:
    """Add up one agent's rows: attempts, time, tokens and cost, and its status."""
    attempts = 0
    duration_ms = 0
    deployment = None
    input_tokens = 0
    output_tokens = 0
    cost_usd = 0.0
    for row in rows:
        # A skipped agent's row has no attempt.
        if row.attempt is not None:
            attempts = attempts + 1
        if row.duration_ms is not None:
            duration_ms = duration_ms + row.duration_ms
        if row.deployment is not None:
            deployment = row.deployment
        if row.input_tokens is not None and row.output_tokens is not None:
            input_tokens = input_tokens + row.input_tokens
            output_tokens = output_tokens + row.output_tokens
        if row.cost_usd is not None:
            cost_usd = cost_usd + row.cost_usd
    return AgentProgress(
        agent=agent,
        status=agent_status(rows, finished, max_attempts),
        attempts=attempts,
        duration_ms=duration_ms,
        deployment=deployment,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost_usd,
    )


def agent_status(rows: list[TraceRow], finished: bool, max_attempts: int) -> str:
    """Return an agent's status from its latest row (FR-3)."""
    if not rows:
        return "pending"
    last = rows[-1]
    if last.status == "skipped" or last.status == "succeeded":
        return last.status
    if last.status == "unfinished":
        if last.attempt == 1:
            return "running"
        return "retrying"
    # A failed attempt: the next one comes only while the case runs, if the
    # error is worth retrying and attempts are left (the RetryPolicy's rule).
    if finished or last.retryable is not True:
        return "failed"
    if last.attempt is None or last.attempt >= max_attempts:
        return "failed"
    return "retrying"


def key_result(agent: AgentName, slot: dict[str, JsonValue]) -> str:
    """Return the one line that sums up what an agent produced.

    The slot is the agent's result as stored: in the final state, or in the
    "produced" payload of its succeeded event while the case runs. An empty
    slot means the agent failed or was skipped.
    """
    if slot == {}:
        return "no result"
    if agent == AgentName.INTAKE:
        intake = IntakeResult.model_validate(slot)
        return f"{intake.processability} · {counted(len(intake.issues), 'issue')}"
    if agent == AgentName.ENRICHMENT:
        enrichment = EnrichmentResult.model_validate(slot)
        findings = counted(len(enrichment.findings), "finding")
        return f"{findings} · {counted(len(enrichment.conflicts), 'conflict')}"
    if agent == AgentName.RISK_SCORING:
        risk = RiskAssessment.model_validate(slot)
        return f"Score {risk.score} · {risk.band} band"
    recommendation = Recommendation.model_validate(slot)
    gates = []
    for gate in recommendation.gates_fired:
        gates.append(gate.gate_id)
    if not gates:
        return str(recommendation.outcome)
    return f"{recommendation.outcome} · {', '.join(gates)}"


def agent_key_results(events: list[CaseEvent]) -> dict[AgentName, str]:
    """Return each agent's key result line, read from its succeeded event.

    The succeeded event holds the slot the agent produced, so the same lines can
    be shown while a case runs and after it is decided. An agent with no
    success (pending, failed or skipped) has "no result".
    """
    results = {}
    for agent in AgentName:
        results[agent] = "no result"
    for event in events:
        if event.type != EventType.ATTEMPT_SUCCEEDED or event.agent is None:
            continue
        produced = event.payload["produced"]
        if not isinstance(produced, dict):
            raise ValueError(f"{event.agent} produced no slot")
        slot = produced[event.agent]
        if not isinstance(slot, dict):
            raise ValueError(f"{event.agent} produced a slot that is not an object")
        results[event.agent] = key_result(event.agent, slot)
    return results


def counted(count: int, word: str) -> str:
    """Return a count with its word, for example "1 issue" or "6 findings"."""
    if count == 1:
        return f"1 {word}"
    return f"{count} {word}s"


def escalation_line(escalation: dict[str, JsonValue]) -> str:
    """Return one line saying why a case escalated.

    Cases saved before Phase 8 hold only the reason code, so the agent, error
    and attempts are added only when the slot has them.
    """
    reason = str(escalation["reason_code"])
    if "failed_agent" not in escalation:
        return reason
    checked = Escalation.model_validate(escalation)
    if checked.failed_agent is None or checked.attempts is None:
        return reason
    attempts = counted(checked.attempts, "attempt")
    return (
        f"{reason}: {checked.failed_agent} failed ({checked.error_type}) "
        f"after {attempts}"
    )
