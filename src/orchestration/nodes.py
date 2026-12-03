"""The graph's agent nodes: thin adapters between the case state and each agent (K).

Each node reads its inputs from the state and re-validates them, calls its agent,
records the attempt, and returns only its own slot (ADR-0001).
"""

from collections.abc import Callable
from typing import Any

from langgraph.graph import END
from langgraph.runtime import Runtime
from pydantic import BaseModel, JsonValue, ValidationError

from src.agents.enrichment import enrichment_agent
from src.agents.intake import intake_agent
from src.config import deployment_for
from src.llm.client import LLMClient, LLMResult
from src.llm.errors import NonRetryableError
from src.llm.recording import RecordingLLMClient
from src.orchestration.context import RunContext
from src.orchestration.state import CaseState
from src.schemas.common import AgentName
from src.schemas.intake import IntakeResult, Processability


def run_attempt(
    agent: AgentName,
    runtime: Runtime[RunContext],
    deployment: str,
    received: dict[str, JsonValue],
    call_agent: Callable[[LLMClient], BaseModel],
) -> dict[str, JsonValue]:
    """Run one attempt of an agent, record it, and return the agent's slot value.

    The attempt number comes from LangGraph (execution_info.node_attempt), the one
    counter (R3). A failure is recorded and raised again, so LangGraph can retry
    it; a Pydantic error in our own code becomes NonRetryableError("contract"),
    because a bug does not fix itself on the next attempt (PRD N).

    Args:
        agent: which agent runs; also the name of its slot.
        runtime: LangGraph's handle with the run context and the attempt number.
        deployment: the Foundry deployment the agent calls.
        received: the state slots the agent reads, for the trace.
        call_agent: calls the agent with the LLM client it is given.
    """
    context = runtime.context
    attempt = attempt_number(runtime)
    context.recorder.attempt_started(agent, attempt, received)
    # Keeps the call's tokens and timing, which the agent itself does not return.
    llm = RecordingLLMClient(context.llm)
    try:
        result = call_agent(llm)
    except ValidationError as error:
        contract_error = NonRetryableError("contract", str(error))
        context.recorder.attempt_failed(
            agent, attempt, deployment, contract_error, None
        )
        raise contract_error from error
    except Exception as error:
        context.recorder.attempt_failed(agent, attempt, deployment, error, None)
        raise
    slot: dict[str, JsonValue] = result.model_dump(mode="json")
    produced: dict[str, JsonValue] = {agent: slot}
    context.recorder.attempt_succeeded(agent, attempt, produced, last_call(llm))
    return slot


def attempt_number(runtime: Runtime[RunContext]) -> int:
    """Return LangGraph's count of tries for this node: 1, 2, 3 ...

    Raises:
        RuntimeError: the node was called outside a graph run, where LangGraph
            gives no execution info.
    """
    if runtime.execution_info is None:
        raise RuntimeError("a node must run inside a graph run")
    return runtime.execution_info.node_attempt


def last_call(llm: RecordingLLMClient) -> LLMResult[Any] | None:
    """Return the attempt's LLM call, or None when the agent skipped the model."""
    if not llm.calls:
        return None
    return llm.calls[-1]


def intake_node(state: CaseState, runtime: Runtime[RunContext]) -> CaseState:
    """Run Intake on the submitted application and fill the intake slot."""
    settings = runtime.context.settings
    policy = runtime.context.policy
    # The fallback to the other model on the last attempt comes with the
    # RetryPolicy in Phase 8; until then every attempt uses the primary model.
    deployment = deployment_for(settings, settings.model_intake)
    application_raw = state["application_raw"]

    def call_agent(llm: LLMClient) -> BaseModel:
        """Call Intake with this case's inputs and the given LLM client."""
        return intake_agent(
            application_raw, policy, llm, deployment, settings.effort_intake
        )

    received: dict[str, JsonValue] = {"application_raw": application_raw}
    slot = run_attempt(AgentName.INTAKE, runtime, deployment, received, call_agent)
    return {"intake": slot}


def enrichment_node(state: CaseState, runtime: Runtime[RunContext]) -> CaseState:
    """Run Enrichment on the application and Intake's result; fill its slot."""
    context = runtime.context
    settings = context.settings
    deployment = deployment_for(settings, settings.model_enrichment)
    application_raw = state["application_raw"]
    intake_slot = state["intake"]

    def call_agent(llm: LLMClient) -> BaseModel:
        """Re-validate Intake's result, then call Enrichment with it."""
        # Parse, don't trust: a malformed slot fails here, at the next boundary.
        intake = IntakeResult.model_validate(intake_slot)
        return enrichment_agent(
            application_raw,
            intake,
            context.sources,
            context.policy,
            llm,
            deployment,
            settings.effort_enrichment,
        )

    received: dict[str, JsonValue] = {
        "application_raw": application_raw,
        "intake": intake_slot,
    }
    slot = run_attempt(AgentName.ENRICHMENT, runtime, deployment, received, call_agent)
    return {"enrichment": slot}


def route_after_intake(state: CaseState) -> str:
    """Send a processable case on to Enrichment, and end an unprocessable one.

    Phase 6 sends the unprocessable case to the escalate node instead of the end.
    """
    intake = IntakeResult.model_validate(state["intake"])
    if intake.processability == Processability.NONE:
        return END
    return AgentName.ENRICHMENT
