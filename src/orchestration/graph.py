"""The LangGraph workflow: Intake, then Enrichment (Phase 5 of PRD K)."""

from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from src.orchestration.context import RunContext
from src.orchestration.nodes import enrichment_node, intake_node, route_after_intake
from src.orchestration.state import CaseState
from src.schemas.common import AgentName


# CompiledStateGraph has four type parameters (state, context, input, output);
# Any for all four keeps the signature readable.
def build_graph() -> CompiledStateGraph[Any, Any, Any, Any]:
    """Build the two-agent graph: Intake, then Enrichment unless Intake found NONE.

    The graph holds no case data and no tools, so one graph can run any number of
    cases; each run gets its own state and RunContext.
    """
    # context_schema tells LangGraph what each run passes as context=, which it
    # hands to the nodes as runtime.context.
    builder = StateGraph(CaseState, context_schema=RunContext)
    builder.add_node(AgentName.INTAKE, intake_node)
    builder.add_node(AgentName.ENRICHMENT, enrichment_node)
    builder.add_edge(START, AgentName.INTAKE)
    # After Intake, route_after_intake names the next node; the list says which
    # names it may return, so LangGraph can draw and check the graph.
    builder.add_conditional_edges(
        AgentName.INTAKE, route_after_intake, [AgentName.ENRICHMENT, END]
    )
    builder.add_edge(AgentName.ENRICHMENT, END)
    return builder.compile()
