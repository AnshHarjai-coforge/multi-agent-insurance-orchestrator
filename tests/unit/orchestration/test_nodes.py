from langgraph.runtime import Runtime

from src.orchestration.nodes import agents_after, decide, escalate_node
from src.schemas.common import AgentName
from src.schemas.recommendation import ReasonCode
from src.schemas.trace import EventType
from tests.helpers import make_failure_escalation, make_run_context, stored_events


def _escalate_after_failure(tmp_path, agent):
    """Run escalate on a state whose escalation the error handler already wrote."""
    context = make_run_context(tmp_path)
    escalation = make_failure_escalation(agent).model_dump(mode="json")
    state = {"escalation": escalation}
    return escalate_node(state, Runtime(context=context))


def _skipped_agents(tmp_path):
    """Return the agents of the recorded agent.skipped events, in order."""
    agents = []
    for event in stored_events(tmp_path):
        if event.type == EventType.AGENT_SKIPPED:
            agents.append(event.agent)
    return agents


def _escalated_payload(tmp_path):
    """Return the payload of the recorded case.escalated event."""
    for event in stored_events(tmp_path):
        if event.type == EventType.CASE_ESCALATED:
            return event.payload
    raise AssertionError("no case.escalated event")


# ---------- agents_after ----------


def test_agents_after_intake_are_the_three_later_agents():
    agents = agents_after(AgentName.INTAKE)

    assert agents == [
        AgentName.ENRICHMENT,
        AgentName.RISK_SCORING,
        AgentName.RECOMMENDATION,
    ]


def test_agents_after_recommendation_are_none():
    agents = agents_after(AgentName.RECOMMENDATION)

    assert agents == []


# ---------- escalate after an agent failure ----------


def test_escalate_after_a_failed_agent_skips_only_the_agents_after_it(tmp_path):
    _escalate_after_failure(tmp_path, AgentName.RISK_SCORING)

    assert _skipped_agents(tmp_path) == [AgentName.RECOMMENDATION]


def test_escalate_after_a_failed_recommendation_skips_no_agent(tmp_path):
    _escalate_after_failure(tmp_path, AgentName.RECOMMENDATION)

    assert _skipped_agents(tmp_path) == []


def test_escalate_after_a_failed_agent_leaves_the_escalation_slot_alone(tmp_path):
    update = _escalate_after_failure(tmp_path, AgentName.ENRICHMENT)

    assert "escalation" not in update


def test_escalate_after_a_failed_agent_records_the_handlers_escalation(tmp_path):
    _escalate_after_failure(tmp_path, AgentName.ENRICHMENT)

    assert _escalated_payload(tmp_path) == {
        "escalation": make_failure_escalation(AgentName.ENRICHMENT).model_dump(
            mode="json"
        )
    }


# ---------- escalate on an unusable application ----------


def test_escalate_unusable_application_names_no_failed_agent(tmp_path):
    context = make_run_context(tmp_path)

    update = escalate_node({"escalation": {}}, Runtime(context=context))

    assert update["escalation"]["failed_agent"] is None


# ---------- decide ----------


def test_decide_after_a_refusal_refers_with_model_refusal():
    escalation = make_failure_escalation(
        AgentName.RISK_SCORING, ReasonCode.MODEL_REFUSAL
    )
    state = {"recommendation": {}, "escalation": escalation.model_dump(mode="json")}

    decision = decide(state, "2026.1")

    assert decision.reason_codes == [ReasonCode.MODEL_REFUSAL]
