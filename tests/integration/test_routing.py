"""Which path a case takes through the graph, and how each path ends (PRD K)."""

from src.orchestration.graph import build_graph
from src.orchestration.nodes import ESCALATE, route_after_intake
from src.schemas.common import AgentName
from src.schemas.intake import Processability
from src.schemas.trace import EventType
from tests.helpers import (
    ExplodingLLMClient,
    load_scenario_raw,
    make_intake_result,
    make_policy,
    make_run_context,
    stored_events,
)

FULL_PATH = [
    "intake",
    "enrichment",
    "risk_scoring",
    "recommendation",
    "record_decision",
]
ESCALATION_PATH = ["intake", "escalate", "record_decision"]


def _state_with_intake(processability):
    """Return a case state whose intake slot has the given processability."""
    intake = make_intake_result().model_copy(update={"processability": processability})
    return {"intake": intake.model_dump(mode="json")}


def _nodes_visited(context, scenario_id):
    """Run a scenario through the graph and return the nodes that ran, in order."""
    visited = []
    updates = build_graph(context.settings).stream(
        {"application_raw": load_scenario_raw(scenario_id)},
        context=context,
        stream_mode="updates",
    )
    for update in updates:
        for node in update:
            visited.append(node)
    return visited


def _run(context, scenario_id):
    """Run a scenario through the graph and return the final state."""
    return build_graph(context.settings).invoke(
        {"application_raw": load_scenario_raw(scenario_id)}, context=context
    )


def _run_scenario(tmp_path, scenario_id):
    """Run a scenario on its offline answers and return the final state."""
    return _run(make_run_context(tmp_path, scenario_id), scenario_id)


def _event_types(tmp_path):
    """Return the type of every recorded event, in order."""
    types = []
    for event in stored_events(tmp_path):
        types.append(event.type)
    return types


def _events_after_intake(tmp_path):
    """Return [type, agent] for every recorded event after Intake's attempt."""
    pairs = []
    for event in stored_events(tmp_path):
        if event.agent != AgentName.INTAKE:
            pairs.append([event.type, event.agent])
    return pairs


# ---------- route_after_intake ----------


def test_route_after_intake_none_goes_to_escalate():
    state = _state_with_intake(Processability.NONE)

    route = route_after_intake(state)

    assert route == ESCALATE


def test_route_after_intake_full_goes_to_enrichment():
    state = _state_with_intake(Processability.FULL)

    route = route_after_intake(state)

    assert route == AgentName.ENRICHMENT


def test_route_after_intake_partial_goes_to_enrichment():
    state = _state_with_intake(Processability.PARTIAL)

    route = route_after_intake(state)

    assert route == AgentName.ENRICHMENT


# ---------- the path each kind of case takes ----------


def test_graph_approve_case_runs_the_four_agents_then_records_the_decision(
    tmp_path,
):
    context = make_run_context(tmp_path, "SCN-01")

    visited = _nodes_visited(context, "SCN-01")

    assert visited == FULL_PATH


def test_graph_refer_case_runs_the_four_agents_then_records_the_decision(tmp_path):
    context = make_run_context(tmp_path, "SCN-04")

    visited = _nodes_visited(context, "SCN-04")

    assert visited == FULL_PATH


def test_graph_unusable_application_escalates_then_records_the_decision(tmp_path):
    context = make_run_context(tmp_path, "SCN-09")

    visited = _nodes_visited(context, "SCN-09")

    assert visited == ESCALATION_PATH


def test_graph_unusable_application_makes_no_llm_call(tmp_path):
    # The exploding client fails the run if any step calls the model.
    context = make_run_context(tmp_path, "SCN-09", llm=ExplodingLLMClient())

    visited = _nodes_visited(context, "SCN-09")

    assert visited == ESCALATION_PATH


# ---------- how the escalation path ends ----------


def test_escalate_writes_invalid_application_as_the_reason(tmp_path):
    final = _run_scenario(tmp_path, "SCN-09")

    assert final["escalation"] == {
        "reason_code": "INVALID_APPLICATION",
        "failed_agent": None,
        "error_type": None,
        "attempts": None,
    }


def test_escalated_case_is_decided_refer(tmp_path):
    final = _run_scenario(tmp_path, "SCN-09")

    assert final["system_decision"]["outcome"] == "REFER"


def test_escalated_case_decision_gives_the_escalation_reason(tmp_path):
    final = _run_scenario(tmp_path, "SCN-09")

    assert final["system_decision"]["reason_codes"] == ["INVALID_APPLICATION"]


def test_escalated_case_records_each_skipped_agent_then_the_escalation(tmp_path):
    _run_scenario(tmp_path, "SCN-09")

    assert _events_after_intake(tmp_path) == [
        [EventType.AGENT_SKIPPED, AgentName.ENRICHMENT],
        [EventType.AGENT_SKIPPED, AgentName.RISK_SCORING],
        [EventType.AGENT_SKIPPED, AgentName.RECOMMENDATION],
        [EventType.CASE_ESCALATED, None],
        [EventType.CASE_DECIDED, None],
    ]


def test_escalated_case_leaves_the_skipped_agents_slots_empty(tmp_path):
    final = _run_scenario(tmp_path, "SCN-09")

    assert [final["enrichment"], final["risk_scoring"], final["recommendation"]] == [
        {},
        {},
        {},
    ]


# ---------- how the full path ends ----------


def test_approve_case_is_decided_approve(tmp_path):
    final = _run_scenario(tmp_path, "SCN-01")

    assert final["system_decision"]["outcome"] == "APPROVE"


def test_approve_case_decision_gives_the_recommendations_reason_codes(tmp_path):
    final = _run_scenario(tmp_path, "SCN-01")

    assert final["system_decision"]["reason_codes"] == ["APPROVE_BAND"]


def test_refer_case_is_decided_refer(tmp_path):
    final = _run_scenario(tmp_path, "SCN-04")

    assert final["system_decision"]["outcome"] == "REFER"


def test_refer_case_decision_gives_the_recommendations_reason_codes(tmp_path):
    final = _run_scenario(tmp_path, "SCN-04")

    assert final["system_decision"]["reason_codes"] == ["MATERIAL_CONFLICT"]


def test_decision_records_the_policy_version(tmp_path):
    final = _run_scenario(tmp_path, "SCN-01")

    assert (
        final["system_decision"]["policy_version"] == make_policy().meta.policy_version
    )


def test_full_path_case_has_no_escalation(tmp_path):
    final = _run_scenario(tmp_path, "SCN-01")

    assert final["escalation"] == {}


def test_full_path_case_records_the_decision_last(tmp_path):
    _run_scenario(tmp_path, "SCN-01")

    assert stored_events(tmp_path)[-1].type == EventType.CASE_DECIDED


def test_full_path_case_skips_no_agent(tmp_path):
    _run_scenario(tmp_path, "SCN-01")

    assert EventType.AGENT_SKIPPED not in _event_types(tmp_path)
