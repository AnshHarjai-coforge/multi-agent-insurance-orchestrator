"""All 13 scenarios through the service and the compiled graph, on offline answers.

Each test submits one scenario with the fake LLM and checks one thing against the
hand-worked expectation in scenarios.json, or against the trace.
"""

import pytest

from src.schemas.case import CaseRecord
from src.schemas.common import AgentName
from src.schemas.evidence import EvidenceStatus
from src.schemas.recommendation import Outcome
from src.schemas.scenario import Scenario
from src.schemas.trace import CaseEvent, EventType
from src.service.build import build_llm
from src.service.case_service import get_case_events, submit_case, trace_rows
from tests.helpers import (
    FIXED_TIME,
    FixedClock,
    load_scenario_raw,
    load_scenarios,
    make_components,
    make_settings,
)

ALL_AGENTS = [
    AgentName.INTAKE,
    AgentName.ENRICHMENT,
    AgentName.RISK_SCORING,
    AgentName.RECOMMENDATION,
]


def _scenario_params():
    """Return every scenario as a test case."""
    params = []
    for scenario in load_scenarios():
        params.append(pytest.param(scenario))
    return params


def _approve_or_deny_scenarios():
    """Return the scenarios expected to end APPROVE or DENY."""
    params = []
    for scenario in load_scenarios():
        if scenario.expected.outcome != Outcome.REFER:
            params.append(pytest.param(scenario))
    return params


def _scenario_id(scenario: Scenario) -> str:
    """Name a test case after its scenario."""
    return scenario.scenario_id


def _submit(tmp_path, scenario):
    """Submit a scenario on its offline answers and its fault plan, if it has one.

    Returns the case and its events.
    """
    components = make_components(tmp_path)
    scenario_id = scenario.scenario_id
    settings = make_settings()
    record = submit_case(
        load_scenario_raw(scenario_id),
        scenario_id,
        build_llm(settings, scenario_id, scenario.fault_plan),
        components,
        settings,
        FixedClock([FIXED_TIME] * 50),
    )
    return record, get_case_events(components.store, record.case_id)


def _slot(record: CaseRecord, name: str) -> dict:
    """Return one slot of the case's final state ({} when no step filled it)."""
    if record.final_state is None:
        raise AssertionError("the case has no final state")
    return record.final_state[name]


def _score(record: CaseRecord) -> int | None:
    """Return the risk score, or None when risk scoring never ran."""
    risk = _slot(record, "risk_scoring")
    if not risk:
        return None
    return risk["score"]


def _gates_fired(record: CaseRecord) -> list[str]:
    """Return the IDs of the gates that fired; none when there is no recommendation."""
    gates = []
    recommendation = _slot(record, "recommendation")
    if not recommendation:
        return gates
    for gate in recommendation["gates_fired"]:
        gates.append(gate["gate_id"])
    return gates


def _agents_accounted_for(events: list[CaseEvent]) -> list[AgentName]:
    """Return the agents that succeeded, failed or were skipped, in pipeline order."""
    ended = []
    for event in events:
        if event.type in [
            EventType.ATTEMPT_SUCCEEDED,
            EventType.ATTEMPT_FAILED,
            EventType.AGENT_SKIPPED,
        ]:
            ended.append(event.agent)
    agents = []
    for agent in ALL_AGENTS:
        if agent in ended:
            agents.append(agent)
    return agents


def _attempts_missing_a_part(events: list[CaseEvent]) -> list[str]:
    """Return one line per attempt event without what it received or produced."""
    missing = []
    for event in events:
        if event.type == EventType.ATTEMPT_STARTED and "received" not in event.payload:
            missing.append(f"{event.agent} start has no received")
        if (
            event.type == EventType.ATTEMPT_SUCCEEDED
            and "produced" not in event.payload
        ):
            missing.append(f"{event.agent} success has no produced")
    return missing


def _row_statuses(events: list[CaseEvent]) -> list[str]:
    """Return the status of each row of the trace table."""
    statuses = []
    for row in trace_rows(events):
        statuses.append(row.status)
    return statuses


def _llm_calls_with_tokens(events: list[CaseEvent]) -> int:
    """Count the successful attempts that recorded their LLM call's tokens."""
    count = 0
    for event in events:
        if event.type == EventType.ATTEMPT_SUCCEEDED:
            if "input_tokens" in event.payload and "output_tokens" in event.payload:
                count = count + 1
    return count


def _expected_llm_calls(scenario: Scenario) -> int:
    """Count the model calls that succeed in a scenario.

    Every agent calls the model once, except on an unusable application (none),
    and except when a fault plan makes an agent fail on every attempt: then only
    the agents before it succeed.
    """
    if scenario.expected.processability == "NONE":
        return 0
    plan = scenario.fault_plan
    if plan is not None and plan.timeouts >= make_settings().max_attempts:
        return ALL_AGENTS.index(plan.agent)
    return 4


def _scenario(scenario_id: str) -> Scenario:
    """Return one scenario from the catalogue."""
    for scenario in load_scenarios():
        if scenario.scenario_id == scenario_id:
            return scenario
    raise AssertionError(f"no scenario {scenario_id}")


def _risk_scoring_deployments(events: list[CaseEvent]) -> list[str | None]:
    """Return the deployment each risk scoring attempt called, in order."""
    deployments = []
    for row in trace_rows(events):
        if row.agent == AgentName.RISK_SCORING:
            deployments.append(row.deployment)
    return deployments


# ---------- the decision ----------


@pytest.mark.parametrize("scenario", _scenario_params(), ids=_scenario_id)
def test_scenario_reaches_its_expected_outcome(tmp_path, scenario):
    record, _ = _submit(tmp_path, scenario)

    assert record.outcome == scenario.expected.outcome


@pytest.mark.parametrize("scenario", _scenario_params(), ids=_scenario_id)
def test_scenario_decision_gives_the_expected_reason_codes(tmp_path, scenario):
    record, _ = _submit(tmp_path, scenario)

    assert _slot(record, "system_decision")["reason_codes"] == (
        scenario.expected.reason_codes
    )


@pytest.mark.parametrize("scenario", _scenario_params(), ids=_scenario_id)
def test_scenario_intake_finds_the_expected_processability(tmp_path, scenario):
    record, _ = _submit(tmp_path, scenario)

    assert _slot(record, "intake")["processability"] == (
        scenario.expected.processability
    )


@pytest.mark.parametrize("scenario", _scenario_params(), ids=_scenario_id)
def test_scenario_risk_score_matches_the_hand_worked_score(tmp_path, scenario):
    record, _ = _submit(tmp_path, scenario)

    assert _score(record) == scenario.expected.score


@pytest.mark.parametrize("scenario", _scenario_params(), ids=_scenario_id)
def test_scenario_fires_the_expected_gates(tmp_path, scenario):
    record, _ = _submit(tmp_path, scenario)

    assert _gates_fired(record) == scenario.expected.gates


@pytest.mark.parametrize("scenario", _approve_or_deny_scenarios(), ids=_scenario_id)
def test_scenario_approve_or_deny_cites_only_verified_evidence(tmp_path, scenario):
    record, _ = _submit(tmp_path, scenario)

    assert _slot(record, "recommendation")["cited_evidence_status"] == (
        EvidenceStatus.VERIFIED
    )


# ---------- the trace ----------


@pytest.mark.parametrize("scenario", _scenario_params(), ids=_scenario_id)
def test_scenario_trace_shows_every_agent_as_run_failed_or_skipped(tmp_path, scenario):
    _, events = _submit(tmp_path, scenario)

    assert _agents_accounted_for(events) == ALL_AGENTS


@pytest.mark.parametrize("scenario", _scenario_params(), ids=_scenario_id)
def test_scenario_trace_ends_with_the_decision(tmp_path, scenario):
    _, events = _submit(tmp_path, scenario)

    assert events[-1].type == EventType.CASE_DECIDED


@pytest.mark.parametrize("scenario", _scenario_params(), ids=_scenario_id)
def test_scenario_every_attempt_records_what_it_received_and_produced(
    tmp_path, scenario
):
    _, events = _submit(tmp_path, scenario)

    assert _attempts_missing_a_part(events) == []


@pytest.mark.parametrize("scenario", _scenario_params(), ids=_scenario_id)
def test_scenario_no_attempt_is_left_unfinished(tmp_path, scenario):
    _, events = _submit(tmp_path, scenario)

    assert "unfinished" not in _row_statuses(events)


@pytest.mark.parametrize("scenario", _scenario_params(), ids=_scenario_id)
def test_scenario_every_llm_call_records_its_tokens(tmp_path, scenario):
    _, events = _submit(tmp_path, scenario)

    assert _llm_calls_with_tokens(events) == _expected_llm_calls(scenario)


# ---------- the failure scenarios ----------


def test_scn07_risk_scoring_recovers_on_its_third_attempt(tmp_path):
    record, _ = _submit(tmp_path, _scenario("SCN-07"))

    assert record.final_state["escalation"] == {}


def test_scn07_third_risk_scoring_attempt_runs_on_the_fallback_model(tmp_path):
    _, events = _submit(tmp_path, _scenario("SCN-07"))

    assert _risk_scoring_deployments(events) == [
        "claude-sonnet-5",
        "claude-sonnet-5",
        "claude-opus-5",
    ]


def test_scn08_escalation_names_risk_scoring_after_three_timeouts(tmp_path):
    record, _ = _submit(tmp_path, _scenario("SCN-08"))

    assert record.final_state["escalation"] == {
        "reason_code": "PIPELINE_FAILURE",
        "failed_agent": "risk_scoring",
        "error_type": "timeout",
        "attempts": 3,
    }
