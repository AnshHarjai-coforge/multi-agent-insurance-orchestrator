"""Retry, then escalate (PRD N, lab Part 5): through the service and the real graph.

Each test runs a scenario on its offline answers, with an LLM client that makes
one agent's first calls fail, and checks one thing about how the case ended.
"""

import pytest

from src.llm.errors import LLMRefusalError, NonRetryableError, RetryableError
from src.schemas.case import CaseStatus
from src.schemas.common import AgentName
from src.schemas.recommendation import Outcome, ReasonCode
from src.schemas.trace import EventType
from src.service.case_service import get_case_events, trace_rows
from tests.helpers import (
    FailingLLMClient,
    make_components,
    offline_llm,
    submit_scenario,
)

ALL_AGENTS = [
    AgentName.INTAKE,
    AgentName.ENRICHMENT,
    AgentName.RISK_SCORING,
    AgentName.RECOMMENDATION,
]


def _timeout():
    """Return a fresh timeout error, as the gateway raises it."""
    return RetryableError("timeout", "the call timed out")


def _run(tmp_path, errors, agent=AgentName.RISK_SCORING, scenario_id="SCN-01"):
    """Run a scenario; the agent's first calls raise the errors. Return case, events."""
    components = make_components(tmp_path)
    llm = FailingLLMClient(offline_llm(scenario_id), agent, errors)
    record = submit_scenario(components, scenario_id, llm)
    return record, get_case_events(components.store, record.case_id)


def _attempts(events, agent):
    """Return how many attempts the agent started."""
    count = 0
    for event in events:
        if event.type == EventType.ATTEMPT_STARTED and event.agent == agent:
            count = count + 1
    return count


def _deployments(events, agent):
    """Return the deployment each of the agent's attempts called, in order."""
    deployments = []
    for row in trace_rows(events):
        if row.agent == agent and row.attempt is not None:
            deployments.append(row.deployment)
    return deployments


def _skipped(events):
    """Return the agents recorded as skipped, in order."""
    agents = []
    for event in events:
        if event.type == EventType.AGENT_SKIPPED:
            agents.append(event.agent)
    return agents


def _escalation(record):
    """Return the case's escalation slot ({} when it did not escalate)."""
    if record.final_state is None:
        raise AssertionError("the case has no final state")
    return record.final_state["escalation"]


def _filled_slots(record):
    """Return the agents whose slot holds a result, in pipeline order."""
    if record.final_state is None:
        raise AssertionError("the case has no final state")
    filled = []
    for agent in ALL_AGENTS:
        if record.final_state[agent]:
            filled.append(agent)
    return filled


# ---------- a temporary failure recovers ----------


def test_two_timeouts_recover_on_the_third_attempt(tmp_path):
    _, events = _run(tmp_path, [_timeout(), _timeout()])

    assert _attempts(events, AgentName.RISK_SCORING) == 3


def test_two_timeouts_leave_the_outcome_unchanged(tmp_path):
    record, _ = _run(tmp_path, [_timeout(), _timeout()])

    assert record.outcome == Outcome.APPROVE


def test_two_timeouts_third_attempt_calls_the_fallback_deployment(tmp_path):
    _, events = _run(tmp_path, [_timeout(), _timeout()])

    assert _deployments(events, AgentName.RISK_SCORING) == [
        "claude-sonnet-5",
        "claude-sonnet-5",
        "claude-opus-5",
    ]


def test_malformed_output_is_retried(tmp_path):
    error = RetryableError("output_invalid", "the answer broke the schema", 900, 40)

    _, events = _run(tmp_path, [error])

    assert _attempts(events, AgentName.RISK_SCORING) == 2


# ---------- a persistent failure escalates ----------


def test_persistent_timeout_ends_the_case_without_raising(tmp_path):
    record, _ = _run(tmp_path, [_timeout(), _timeout(), _timeout()])

    assert record.status == CaseStatus.DECIDED


def test_persistent_timeout_refers_the_case(tmp_path):
    record, _ = _run(tmp_path, [_timeout(), _timeout(), _timeout()])

    assert record.outcome == Outcome.REFER


def test_persistent_timeout_gives_pipeline_failure(tmp_path):
    record, _ = _run(tmp_path, [_timeout(), _timeout(), _timeout()])

    assert record.final_state["system_decision"]["reason_codes"] == [
        ReasonCode.PIPELINE_FAILURE
    ]


def test_persistent_timeout_escalation_names_agent_error_and_attempts(tmp_path):
    record, _ = _run(tmp_path, [_timeout(), _timeout(), _timeout()])

    assert _escalation(record) == {
        "reason_code": "PIPELINE_FAILURE",
        "failed_agent": "risk_scoring",
        "error_type": "timeout",
        "attempts": 3,
    }


def test_persistent_timeout_never_calls_recommendation(tmp_path):
    _, events = _run(tmp_path, [_timeout(), _timeout(), _timeout()])

    assert _attempts(events, AgentName.RECOMMENDATION) == 0


def test_persistent_timeout_skips_only_the_agents_after_the_failed_one(tmp_path):
    _, events = _run(tmp_path, [_timeout(), _timeout(), _timeout()])

    assert _skipped(events) == [AgentName.RECOMMENDATION]


def test_persistent_timeout_keeps_the_earlier_agents_results(tmp_path):
    record, _ = _run(tmp_path, [_timeout(), _timeout(), _timeout()])

    assert _filled_slots(record) == [AgentName.INTAKE, AgentName.ENRICHMENT]


# ---------- failures that are not retried ----------


def test_refusal_is_not_retried_and_so_never_reaches_the_fallback(tmp_path):
    _, events = _run(tmp_path, [LLMRefusalError("declined", 800, 5)])

    assert _deployments(events, AgentName.RISK_SCORING) == ["claude-sonnet-5"]


def test_refusal_escalates_with_model_refusal(tmp_path):
    record, _ = _run(tmp_path, [LLMRefusalError("declined", 800, 5)])

    assert record.final_state["system_decision"]["reason_codes"] == [
        ReasonCode.MODEL_REFUSAL
    ]


def test_configuration_error_is_not_retried(tmp_path):
    error = NonRetryableError("configuration", "deployment not found")

    _, events = _run(tmp_path, [error])

    assert _attempts(events, AgentName.RISK_SCORING) == 1


def test_configuration_error_escalates_with_pipeline_failure(tmp_path):
    error = NonRetryableError("configuration", "deployment not found")

    record, _ = _run(tmp_path, [error])

    assert record.final_state["system_decision"]["reason_codes"] == [
        ReasonCode.PIPELINE_FAILURE
    ]


def test_bug_in_our_code_is_not_retried_and_records_unexpected(tmp_path):
    record, _ = _run(tmp_path, [RuntimeError("a bug")])

    assert _escalation(record)["error_type"] == "unexpected"


# ---------- no silent answer ----------


@pytest.mark.parametrize("scenario_id", ["SCN-01", "SCN-02"])
@pytest.mark.parametrize("agent", ALL_AGENTS)
def test_a_failed_agent_never_yields_approve_or_deny(tmp_path, agent, scenario_id):
    errors = [_timeout(), _timeout(), _timeout()]

    record, _ = _run(tmp_path, errors, agent, scenario_id)

    assert record.outcome == Outcome.REFER


def test_failed_intake_skips_the_three_later_agents(tmp_path):
    errors = [_timeout(), _timeout(), _timeout()]

    _, events = _run(tmp_path, errors, AgentName.INTAKE)

    assert _skipped(events) == [
        AgentName.ENRICHMENT,
        AgentName.RISK_SCORING,
        AgentName.RECOMMENDATION,
    ]
