"""The graph's nodes (PRD K): one adapter per agent, then escalate and record_decision.

Each agent node reads its inputs from the state and re-validates them, calls its
agent, records the attempt, and returns only its own slot (ADR-0001). escalate
and record_decision are plain Python with no LLM call.
"""

from collections.abc import Callable
from typing import Any

from langgraph.runtime import Runtime
from pydantic import BaseModel, JsonValue, ValidationError

from src.agents.enrichment import enrichment_agent
from src.agents.intake import intake_agent
from src.agents.recommendation import recommendation_agent
from src.agents.risk_scoring import risk_scoring_agent
from src.config import deployment_for_attempt
from src.llm.client import LLMClient, LLMResult
from src.llm.errors import NonRetryableError
from src.llm.recording import RecordingLLMClient
from src.orchestration.context import RunContext
from src.orchestration.state import CaseState
from src.schemas.case import Escalation, SystemDecision
from src.schemas.common import AgentName
from src.schemas.enrichment import EnrichmentResult
from src.schemas.intake import IntakeResult, Processability
from src.schemas.recommendation import Outcome, ReasonCode, Recommendation
from src.schemas.risk import RiskAssessment

# The names of the two nodes that are not agents.
ESCALATE = "escalate"
RECORD_DECISION = "record_decision"

# agents_after needs the pipeline's order to know which agents an escalation
# skips; the graph's edges alone cannot be read back from a node.
PIPELINE_ORDER = [
    AgentName.INTAKE,
    AgentName.ENRICHMENT,
    AgentName.RISK_SCORING,
    AgentName.RECOMMENDATION,
]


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
        contract_error = NonRetryableError("contract", contract_message(error))
        context.recorder.attempt_failed(
            agent, attempt, deployment, contract_error, last_call(llm)
        )
        # "from None" leaves the original error out of the traceback, because
        # its text quotes the bad values, which can be case data, and LangSmith
        # and the console show the whole traceback.
        raise contract_error from None
    except Exception as error:
        # A call that succeeded before the failure was still billed, so its
        # tokens and cost are recorded on the failed attempt.
        context.recorder.attempt_failed(
            agent, attempt, deployment, error, last_call(llm)
        )
        raise
    slot: dict[str, JsonValue] = result.model_dump(mode="json")
    produced: dict[str, JsonValue] = {agent: slot}
    context.recorder.attempt_succeeded(agent, attempt, produced, last_call(llm))
    return slot


def contract_message(error: ValidationError) -> str:
    """Describe a validation error by field and problem only, never by value.

    str(error) quotes each bad input value, which can be a real name or license
    number, so it must not reach the trace, LangSmith or the console.
    """
    problems = []
    for problem in error.errors(include_input=False, include_url=False):
        location_parts = []
        for part in problem["loc"]:
            location_parts.append(str(part))
        problems.append(f"{'/'.join(location_parts)}: {problem['msg']}")
    return f"{error.error_count()} validation errors: " + "; ".join(problems)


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
    # The last of several attempts uses the other model (ADR-0005).
    deployment = deployment_for_attempt(
        settings, settings.model_intake, attempt_number(runtime)
    )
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
    deployment = deployment_for_attempt(
        settings, settings.model_enrichment, attempt_number(runtime)
    )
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


def risk_scoring_node(state: CaseState, runtime: Runtime[RunContext]) -> CaseState:
    """Run Risk scoring on the application, Intake's and Enrichment's results."""
    context = runtime.context
    settings = context.settings
    deployment = deployment_for_attempt(
        settings, settings.model_risk_scoring, attempt_number(runtime)
    )
    application_raw = state["application_raw"]
    intake_slot = state["intake"]
    enrichment_slot = state["enrichment"]

    def call_agent(llm: LLMClient) -> BaseModel:
        """Re-validate the two earlier results, then call Risk scoring with them."""
        intake = IntakeResult.model_validate(intake_slot)
        enrichment = EnrichmentResult.model_validate(enrichment_slot)
        return risk_scoring_agent(
            application_raw,
            intake,
            enrichment,
            context.sources,
            context.policy,
            llm,
            deployment,
            settings.effort_risk_scoring,
        )

    received: dict[str, JsonValue] = {
        "application_raw": application_raw,
        "intake": intake_slot,
        "enrichment": enrichment_slot,
    }
    slot = run_attempt(
        AgentName.RISK_SCORING, runtime, deployment, received, call_agent
    )
    return {"risk_scoring": slot}


def recommendation_node(state: CaseState, runtime: Runtime[RunContext]) -> CaseState:
    """Run Recommendation on the application and the three earlier results."""
    context = runtime.context
    settings = context.settings
    deployment = deployment_for_attempt(
        settings, settings.model_recommendation, attempt_number(runtime)
    )
    application_raw = state["application_raw"]
    intake_slot = state["intake"]
    enrichment_slot = state["enrichment"]
    risk_slot = state["risk_scoring"]

    def call_agent(llm: LLMClient) -> BaseModel:
        """Re-validate the three earlier results, then call Recommendation."""
        intake = IntakeResult.model_validate(intake_slot)
        enrichment = EnrichmentResult.model_validate(enrichment_slot)
        risk = RiskAssessment.model_validate(risk_slot)
        return recommendation_agent(
            application_raw,
            intake,
            enrichment,
            risk,
            context.sources,
            context.policy,
            llm,
            deployment,
            settings.effort_recommendation,
        )

    received: dict[str, JsonValue] = {
        "application_raw": application_raw,
        "intake": intake_slot,
        "enrichment": enrichment_slot,
        "risk_scoring": risk_slot,
    }
    slot = run_attempt(
        AgentName.RECOMMENDATION, runtime, deployment, received, call_agent
    )
    return {"recommendation": slot}


def escalate_node(state: CaseState, runtime: Runtime[RunContext]) -> CaseState:
    """Send a case to a human: record the agents that never ran, and why.

    Two paths lead here. After an agent failed for good, the error handler has
    already written the escalation, so only the agents after the failed one are
    skipped and the slot is left as it is. After Intake NONE, the three later
    agents never ran and the reason is INVALID_APPLICATION.
    """
    recorder = runtime.context.recorder
    if state["escalation"]:
        escalation = Escalation.model_validate(state["escalation"])
        if escalation.failed_agent is None:
            raise ValueError("an escalation already written must name its agent")
        for agent in agents_after(escalation.failed_agent):
            recorder.agent_skipped(agent)
        recorder.case_escalated(state["escalation"])
        # The slot is already filled; returning it again would change nothing.
        return {}
    for agent in agents_after(AgentName.INTAKE):
        recorder.agent_skipped(agent)
    escalation = Escalation(
        reason_code=ReasonCode.INVALID_APPLICATION,
        failed_agent=None,
        error_type=None,
        attempts=None,
    )
    slot: dict[str, JsonValue] = escalation.model_dump(mode="json")
    recorder.case_escalated(slot)
    return {"escalation": slot}


def agents_after(agent: AgentName) -> list[AgentName]:
    """Return the agents that run after the given one, in pipeline order."""
    later = []
    found = False
    for name in PIPELINE_ORDER:
        if found:
            later.append(name)
        if name == agent:
            found = True
    return later


def record_decision_node(state: CaseState, runtime: Runtime[RunContext]) -> CaseState:
    """Write the case's decision: the recommendation's, or REFER on escalation."""
    context = runtime.context
    decision = decide(state, context.policy.meta.policy_version)
    slot: dict[str, JsonValue] = decision.model_dump(mode="json")
    context.recorder.case_decided(slot)
    return {"system_decision": slot}


def decide(state: CaseState, policy_version: str) -> SystemDecision:
    """Return the recommendation's outcome and reasons, or REFER with the escalation's.

    Exactly one of the two slots is filled: the graph reaches record_decision
    either from Recommendation or from escalate.
    """
    if state["recommendation"]:
        recommendation = Recommendation.model_validate(state["recommendation"])
        return SystemDecision(
            outcome=recommendation.outcome,
            reason_codes=recommendation.reason_codes,
            policy_version=policy_version,
        )
    escalation = Escalation.model_validate(state["escalation"])
    return SystemDecision(
        outcome=Outcome.REFER,
        reason_codes=[escalation.reason_code],
        policy_version=policy_version,
    )


def route_after_intake(state: CaseState) -> str:
    """Send a processable case on to Enrichment, and an unusable one to escalate.

    Enrichment cannot run without a cleaned application, which NONE does not have.
    """
    intake = IntakeResult.model_validate(state["intake"])
    if intake.processability == Processability.NONE:
        return ESCALATE
    return AgentName.ENRICHMENT
