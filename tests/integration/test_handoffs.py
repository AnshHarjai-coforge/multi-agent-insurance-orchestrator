"""Each agent hands its result to the next through the graph (lab steps 3 and 4)."""

import traceback

import pytest
from langgraph.graph import END, START, StateGraph

from src.agents.enrichment import enrichment_agent
from src.agents.intake import intake_agent
from src.llm.errors import NonRetryableError
from src.llm.fake import FakeLLMClient, load_offline_answers
from src.orchestration.context import RunContext
from src.orchestration.graph import build_graph
from src.orchestration.nodes import enrichment_node
from src.orchestration.state import CaseState
from src.schemas.common import AgentName
from src.schemas.intake import IntakeResult
from src.schemas.recommendation import Recommendation
from src.schemas.risk import RiskAssessment
from src.schemas.trace import EventType
from tests.helpers import (
    SYNTHETIC_DIR,
    load_scenario_raw,
    make_llm_result,
    make_run_context,
    stored_events,
)


def _run(context, scenario_id="SCN-01"):
    """Run the graph on a scenario's application; return the last state."""
    return build_graph(context.settings).invoke(
        {"application_raw": load_scenario_raw(scenario_id)}, context=context
    )


def _events(tmp_path):
    """Return every event the run recorded for case C-1."""
    return stored_events(tmp_path)


def _event(tmp_path, event_type, agent):
    """Return the first recorded event of a type for an agent."""
    for event in _events(tmp_path):
        if event.type == event_type and event.agent == agent:
            return event
    raise AssertionError(f"no {event_type} event for {agent}")


def _types_and_agents(tmp_path):
    """Return [type, agent] for every recorded event, in order."""
    pairs = []
    for event in _events(tmp_path):
        pairs.append([event.type, event.agent])
    return pairs


def _attempt_numbers(tmp_path):
    """Return the attempt number of every attempt event, in order."""
    attempts = []
    for event in _events(tmp_path):
        if event.attempt is not None:
            attempts.append(event.attempt)
    return attempts


def _successes_with_tokens(tmp_path):
    """Return, for each successful attempt, whether it recorded token counts."""
    has_tokens = []
    for event in _events(tmp_path):
        if event.type == EventType.ATTEMPT_SUCCEEDED:
            has_tokens.append("input_tokens" in event.payload)
    return has_tokens


def _intake_answer_only():
    """Return a fake client with SCN-01's intake answer and no enrichment answer."""
    answers = load_offline_answers(SYNTHETIC_DIR, "SCN-01")
    return FakeLLMClient({AgentName.INTAKE: answers[AgentName.INTAKE]})


# An intake slot that fails validation and holds the applicant's real name, as a
# restored LLM answer could.
MALFORMED_INTAKE = {"processability": "FULL", "application": "Margaret Chen"}


def _contract_error(tmp_path):
    """Run Enrichment on a malformed intake slot and return the error it raised."""
    context = make_run_context(tmp_path)
    state = {"application_raw": load_scenario_raw("SCN-01"), "intake": MALFORMED_INTAKE}
    with pytest.raises(NonRetryableError) as caught:
        _enrichment_only_graph().invoke(state, context=context)
    return caught.value


class _WrongAnswerClient:
    """Answers every call with a billed result of the wrong shape.

    The call succeeds (1,000 input and 200 output tokens), then the agent fails
    on the answer, so the attempt fails after a billed call.
    """

    def complete(self, agent, deployment, effort, system, user, output_type):
        return make_llm_result(deployment, input_tokens=1_000, output_tokens=200)


def _standalone_intake(context, scenario_id="SCN-01"):
    """Run the Intake agent on its own, outside the graph."""
    return intake_agent(
        load_scenario_raw(scenario_id),
        context.policy,
        context.llm,
        "claude-sonnet-5",
        "low",
    )


def _enrichment_only_graph():
    """Build a graph with only the enrichment node, to feed it any intake slot."""
    builder = StateGraph(CaseState, context_schema=RunContext)
    builder.add_node(AgentName.ENRICHMENT, enrichment_node)
    builder.add_edge(START, AgentName.ENRICHMENT)
    builder.add_edge(AgentName.ENRICHMENT, END)
    return builder.compile()


# ---------- the hand-off ----------


def test_graph_fills_the_enrichment_slot(tmp_path):
    context = make_run_context(tmp_path)

    final = _run(context)

    assert final["enrichment"] != {}


def test_graph_intake_slot_matches_a_standalone_intake_run(tmp_path):
    context = make_run_context(tmp_path)

    final = _run(context)

    assert final["intake"] == _standalone_intake(context).model_dump(mode="json")


def test_graph_enrichment_slot_matches_a_standalone_run(tmp_path):
    context = make_run_context(tmp_path)
    intake = _standalone_intake(context)
    expected = enrichment_agent(
        load_scenario_raw("SCN-01"),
        intake,
        context.sources,
        context.policy,
        context.llm,
        "claude-sonnet-5",
        "low",
    )

    final = _run(context)

    assert final["enrichment"] == expected.model_dump(mode="json")


def test_graph_enrichment_receives_what_intake_produced(tmp_path):
    context = make_run_context(tmp_path)

    _run(context)

    produced = _event(tmp_path, EventType.ATTEMPT_SUCCEEDED, AgentName.INTAKE)
    received = _event(tmp_path, EventType.ATTEMPT_STARTED, AgentName.ENRICHMENT)
    assert (
        received.payload["received"]["intake"] == produced.payload["produced"]["intake"]
    )


def test_graph_risk_scoring_receives_what_enrichment_produced(tmp_path):
    context = make_run_context(tmp_path)

    _run(context)

    produced = _event(tmp_path, EventType.ATTEMPT_SUCCEEDED, AgentName.ENRICHMENT)
    received = _event(tmp_path, EventType.ATTEMPT_STARTED, AgentName.RISK_SCORING)
    assert (
        received.payload["received"]["enrichment"]
        == produced.payload["produced"]["enrichment"]
    )


def test_graph_recommendation_receives_what_risk_scoring_produced(tmp_path):
    context = make_run_context(tmp_path)

    _run(context)

    produced = _event(tmp_path, EventType.ATTEMPT_SUCCEEDED, AgentName.RISK_SCORING)
    received = _event(tmp_path, EventType.ATTEMPT_STARTED, AgentName.RECOMMENDATION)
    assert (
        received.payload["received"]["risk_scoring"]
        == produced.payload["produced"]["risk_scoring"]
    )


def test_graph_risk_scoring_slot_is_a_valid_risk_assessment(tmp_path):
    context = make_run_context(tmp_path)

    final = _run(context)

    assert isinstance(
        RiskAssessment.model_validate(final["risk_scoring"]), RiskAssessment
    )


def test_graph_recommendation_slot_is_a_valid_recommendation(tmp_path):
    context = make_run_context(tmp_path)

    final = _run(context)

    assert isinstance(
        Recommendation.model_validate(final["recommendation"]), Recommendation
    )


def test_graph_intake_slot_is_a_valid_intake_result(tmp_path):
    context = make_run_context(tmp_path)

    final = _run(context)

    assert isinstance(IntakeResult.model_validate(final["intake"]), IntakeResult)


def test_enrichment_node_with_a_malformed_intake_slot_raises_contract_error(
    tmp_path,
):
    context = make_run_context(tmp_path)
    state = {
        "application_raw": load_scenario_raw("SCN-01"),
        "intake": {"processability": "FULL"},
    }

    with pytest.raises(NonRetryableError) as caught:
        _enrichment_only_graph().invoke(state, context=context)

    assert caught.value.error_type == "contract"


def test_contract_error_message_holds_no_value_from_the_case(tmp_path):
    error = _contract_error(tmp_path)

    assert "Margaret" not in str(error)


def test_contract_error_traceback_holds_no_value_from_the_case(tmp_path):
    # LangSmith stores the whole traceback, including any chained error.
    error = _contract_error(tmp_path)

    assert "Margaret" not in "".join(traceback.format_exception(error))


def test_failed_attempt_after_a_billed_call_records_its_tokens(tmp_path):
    context = make_run_context(tmp_path, llm=_WrongAnswerClient())
    with pytest.raises(AttributeError):
        _run(context)

    failed = _event(tmp_path, EventType.ATTEMPT_FAILED, AgentName.INTAKE)

    assert failed.payload["input_tokens"] == 1_000


def test_graph_unprocessable_application_leaves_enrichment_empty(
    tmp_path,
):
    context = make_run_context(tmp_path, "SCN-09")

    final = _run(context, "SCN-09")

    # LangGraph starts every slot as {}, so an empty slot is one no step filled.
    assert final["enrichment"] == {}


# ---------- the trace ----------


def test_graph_records_a_start_and_success_for_each_agent(tmp_path):
    context = make_run_context(tmp_path)

    _run(context)

    assert _types_and_agents(tmp_path) == [
        [EventType.ATTEMPT_STARTED, AgentName.INTAKE],
        [EventType.ATTEMPT_SUCCEEDED, AgentName.INTAKE],
        [EventType.ATTEMPT_STARTED, AgentName.ENRICHMENT],
        [EventType.ATTEMPT_SUCCEEDED, AgentName.ENRICHMENT],
        [EventType.ATTEMPT_STARTED, AgentName.RISK_SCORING],
        [EventType.ATTEMPT_SUCCEEDED, AgentName.RISK_SCORING],
        [EventType.ATTEMPT_STARTED, AgentName.RECOMMENDATION],
        [EventType.ATTEMPT_SUCCEEDED, AgentName.RECOMMENDATION],
        [EventType.CASE_DECIDED, None],
    ]


def test_graph_records_langgraphs_attempt_number(tmp_path):
    context = make_run_context(tmp_path)

    _run(context)

    assert _attempt_numbers(tmp_path) == [1, 1, 1, 1, 1, 1, 1, 1]


def test_graph_records_tokens_for_each_agents_llm_call(tmp_path):
    context = make_run_context(tmp_path)

    _run(context)

    assert _successes_with_tokens(tmp_path) == [True, True, True, True]


def test_graph_records_the_primary_deployment_of_each_agent(tmp_path):
    context = make_run_context(tmp_path)

    _run(context)

    produced = _event(tmp_path, EventType.ATTEMPT_SUCCEEDED, AgentName.ENRICHMENT)
    assert produced.payload["deployment"] == "claude-sonnet-5"


def test_graph_records_opus_as_the_recommendation_deployment(tmp_path):
    context = make_run_context(tmp_path)

    _run(context)

    produced = _event(tmp_path, EventType.ATTEMPT_SUCCEEDED, AgentName.RECOMMENDATION)
    assert produced.payload["deployment"] == "claude-opus-5"


def test_graph_records_a_failed_attempt_before_raising(tmp_path):
    context = make_run_context(tmp_path, llm=_intake_answer_only())

    with pytest.raises(KeyError):
        _run(context)

    assert _types_and_agents(tmp_path)[-1] == [
        EventType.ATTEMPT_FAILED,
        AgentName.ENRICHMENT,
    ]
