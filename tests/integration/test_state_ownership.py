import pytest
from langgraph.graph import END, START, StateGraph

from src.orchestration.state import CaseState, StateOwnershipError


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
