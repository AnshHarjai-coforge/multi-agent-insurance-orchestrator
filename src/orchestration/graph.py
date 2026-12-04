"""The LangGraph workflow: the four agents, escalation and the decision (PRD K)."""

from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from src.config import Settings
from src.orchestration.context import RunContext
from src.orchestration.failure import escalate_on_agent_failure, retry_policy
from src.orchestration.nodes import (
    ESCALATE,
    RECORD_DECISION,
    enrichment_node,
    escalate_node,
    intake_node,
    recommendation_node,
    record_decision_node,
    risk_scoring_node,
    route_after_intake,
)
from src.orchestration.state import CaseState
from src.schemas.common import AgentName


# CompiledStateGraph has four type parameters (state, context, input, output);
# Any for all four keeps the signature readable.
def build_graph(settings: Settings) -> CompiledStateGraph[Any, Any, Any, Any]:
    """Build the graph: the four agents in turn, or escalate after Intake NONE.

    An agent that keeps failing also leads to escalate, through the error
    handler, once its retries (from Settings) are used up. Every path ends at
    record_decision, so every finished case has a decision.
    The graph holds no case data and no tools, so one graph can run any number of
    cases; each run gets its own state and RunContext.
    """
    # context_schema tells LangGraph what each run passes as context=, which it
    # hands to the nodes as runtime.context.
    builder = StateGraph(CaseState, context_schema=RunContext)
    retry = retry_policy(settings)
    # Every agent node retries with the same policy, and when it fails for good
    # LangGraph calls escalate_on_agent_failure instead of raising (PRD K).
    builder.add_node(
        AgentName.INTAKE,
        intake_node,
        retry_policy=retry,
        error_handler=escalate_on_agent_failure,
    )
    builder.add_node(
        AgentName.ENRICHMENT,
        enrichment_node,
        retry_policy=retry,
        error_handler=escalate_on_agent_failure,
    )
    builder.add_node(
        AgentName.RISK_SCORING,
        risk_scoring_node,
        retry_policy=retry,
        error_handler=escalate_on_agent_failure,
    )
    builder.add_node(
        AgentName.RECOMMENDATION,
        recommendation_node,
        retry_policy=retry,
        error_handler=escalate_on_agent_failure,
    )
    builder.add_node(ESCALATE, escalate_node)
    builder.add_node(RECORD_DECISION, record_decision_node)
    builder.add_edge(START, AgentName.INTAKE)
    # After Intake, route_after_intake names the next node; the list says which
    # names it may return, so LangGraph can draw and check the graph.
    builder.add_conditional_edges(
        AgentName.INTAKE, route_after_intake, [AgentName.ENRICHMENT, ESCALATE]
    )
    builder.add_edge(AgentName.ENRICHMENT, AgentName.RISK_SCORING)
    builder.add_edge(AgentName.RISK_SCORING, AgentName.RECOMMENDATION)
    builder.add_edge(AgentName.RECOMMENDATION, RECORD_DECISION)
    builder.add_edge(ESCALATE, RECORD_DECISION)
    builder.add_edge(RECORD_DECISION, END)
    return builder.compile()
