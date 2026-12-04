import pytest
from langgraph.graph import END, START, StateGraph

from src.orchestration.graph import build_graph
from src.orchestration.state import CaseState, StateOwnershipError
from tests.helpers import load_scenario_raw, make_run_context


def _graph_with_two_writers_of_intake():
    """Build a graph whose second step overwrites the slot the first step set."""
    builder = StateGraph(CaseState)
    builder.add_node("first", lambda state: {"intake": {"processability": "FULL"}})
    builder.add_node("second", lambda state: {"intake": {"processability": "NONE"}})
    builder.add_edge(START, "first")
    builder.add_edge("first", "second")
    builder.add_edge("second", END)
    return builder.compile()


# ---------- write-once slots in a real graph ----------


def test_case_state_second_write_of_a_slot_raises_state_ownership_error():
    graph = _graph_with_two_writers_of_intake()

    with pytest.raises(StateOwnershipError):
        graph.invoke({"application_raw": {"application_id": "APP-9001"}})


def _slots_written_per_node(context, scenario_id):
    """Run the graph on a scenario and return {node: keys it wrote}."""
    written = {}
    updates = build_graph(context.settings).stream(
        {"application_raw": load_scenario_raw(scenario_id)},
        context=context,
        stream_mode="updates",
    )
    for update in updates:
        for node in update:
            written[node] = sorted(update[node])
    return written


# ---------- each node writes only its own slot ----------


def test_each_node_on_the_full_path_writes_only_its_own_slot(tmp_path):
    context = make_run_context(tmp_path, "SCN-01")

    written = _slots_written_per_node(context, "SCN-01")

    assert written == {
        "intake": ["intake"],
        "enrichment": ["enrichment"],
        "risk_scoring": ["risk_scoring"],
        "recommendation": ["recommendation"],
        "record_decision": ["system_decision"],
    }


def test_each_node_on_the_escalation_path_writes_only_its_own_slot(tmp_path):
    context = make_run_context(tmp_path, "SCN-09")

    written = _slots_written_per_node(context, "SCN-09")

    assert written == {
        "intake": ["intake"],
        "escalate": ["escalation"],
        "record_decision": ["system_decision"],
    }
