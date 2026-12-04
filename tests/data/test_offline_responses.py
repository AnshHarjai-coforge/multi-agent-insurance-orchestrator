"""The offline LLM answers that `--llm fake` replays: one file per scenario, each
answer accepted by its agent with nothing rejected."""

import pytest

from src.agents.enrichment import enrichment_agent
from src.agents.intake import intake_agent
from src.agents.recommendation import recommendation_agent
from src.agents.risk_scoring import risk_scoring_agent
from src.llm.fake import FakeLLMClient, load_offline_answers
from src.schemas.intake import Processability
from src.schemas.recommendation import ReasonCode
from tests.helpers import (
    SYNTHETIC_DIR,
    find_fact,
    load_application_raw,
    load_scenarios,
    make_policy,
    make_source_store,
    scenario_ids,
)


def _offline_llm(scenario):
    """Return a fake client loaded with a scenario's offline answers."""
    return FakeLLMClient(load_offline_answers(SYNTHETIC_DIR, scenario.scenario_id))


def _raw_application(scenario):
    """Return the application a scenario runs."""
    return load_application_raw(scenario.application_file.removesuffix(".json"))


def _run_intake_offline(scenario):
    """Run the intake agent on a scenario with its offline answers."""
    raw = _raw_application(scenario)
    llm = _offline_llm(scenario)
    return intake_agent(raw, make_policy(), llm, "claude-sonnet-5", "low")


def _run_enrichment_offline(scenario):
    """Run intake, then enrichment, on a scenario with its offline answers."""
    raw = _raw_application(scenario)
    intake = _run_intake_offline(scenario)
    llm = _offline_llm(scenario)
    return enrichment_agent(
        raw, intake, make_source_store(), make_policy(), llm, "claude-sonnet-5", "low"
    )


def _run_risk_scoring_offline(scenario):
    """Run intake, enrichment, then risk scoring on a scenario offline."""
    raw = _raw_application(scenario)
    intake = _run_intake_offline(scenario)
    enrichment = _run_enrichment_offline(scenario)
    llm = _offline_llm(scenario)
    return risk_scoring_agent(
        raw,
        intake,
        enrichment,
        make_source_store(),
        make_policy(),
        llm,
        "claude-sonnet-5",
        "medium",
    )


def _run_recommendation_offline(scenario):
    """Run all four agents on a scenario offline; return the recommendation."""
    raw = _raw_application(scenario)
    intake = _run_intake_offline(scenario)
    enrichment = _run_enrichment_offline(scenario)
    risk = _run_risk_scoring_offline(scenario)
    llm = _offline_llm(scenario)
    return recommendation_agent(
        raw,
        intake,
        enrichment,
        risk,
        make_source_store(),
        make_policy(),
        llm,
        "claude-opus-5",
        "medium",
    )


def _processable_scenarios():
    """Return the scenarios whose case goes on past Intake."""
    scenarios = []
    for scenario in load_scenarios():
        if scenario.expected.processability != Processability.NONE:
            scenarios.append(scenario)
    return scenarios


def _processable_ids():
    """Return the IDs of the scenarios that go on past Intake."""
    ids = []
    for scenario in _processable_scenarios():
        ids.append(scenario.scenario_id)
    return ids


def _decided_by_agents():
    """Return the scenarios whose expected outcome comes from the four agents.

    SCN-08's REFER comes from escalation after every attempt fails, which the
    agents alone cannot show; it is tested with the graph in tests/e2e and
    tests/failure.
    """
    scenarios = []
    for scenario in _processable_scenarios():
        if ReasonCode.PIPELINE_FAILURE not in scenario.expected.reason_codes:
            scenarios.append(scenario)
    return scenarios


def _decided_ids():
    """Return the IDs of the scenarios whose outcome comes from the agents."""
    ids = []
    for scenario in _decided_by_agents():
        ids.append(scenario.scenario_id)
    return ids


def _ids(items, field):
    """Return the value of one ID field from each item, in order."""
    ids = []
    for item in items:
        ids.append(getattr(item, field))
    return ids


# ---------- intake ----------


@pytest.mark.parametrize("scenario", load_scenarios(), ids=scenario_ids())
def test_offline_intake_answer_is_accepted_without_rejections(scenario):
    result = _run_intake_offline(scenario)

    rejected = result.rejected_llm_items

    assert rejected == []


def test_offline_intake_answer_for_scn_11_reports_commercial_use():
    # SCN-11 is referred by gate G7, which needs this fact from the statement.
    scenario = None
    for candidate in load_scenarios():
        if candidate.scenario_id == "SCN-11":
            scenario = candidate

    result = _run_intake_offline(scenario)

    assert find_fact(result.facts, "commercial_use_indicated").value is True


# ---------- enrichment ----------


@pytest.mark.parametrize("scenario", _processable_scenarios(), ids=_processable_ids())
def test_offline_enrichment_answer_is_accepted_without_rejections(scenario):
    result = _run_enrichment_offline(scenario)

    rejected = result.rejected_llm_items

    assert rejected == []


@pytest.mark.parametrize("scenario", _processable_scenarios(), ids=_processable_ids())
def test_offline_enrichment_answer_notes_every_conflict(scenario):
    result = _run_enrichment_offline(scenario)

    note_ids = _ids(result.conflict_notes, "conflict_id")

    assert note_ids == _ids(result.conflicts, "conflict_id")


@pytest.mark.parametrize("scenario", _processable_scenarios(), ids=_processable_ids())
def test_offline_enrichment_answer_notes_every_data_gap(scenario):
    result = _run_enrichment_offline(scenario)

    note_ids = _ids(result.gap_notes, "gap_id")

    assert note_ids == _ids(result.data_gaps, "gap_id")


# ---------- risk scoring ----------


@pytest.mark.parametrize("scenario", _processable_scenarios(), ids=_processable_ids())
def test_offline_risk_scoring_answer_is_accepted_without_rejections(scenario):
    result = _run_risk_scoring_offline(scenario)

    rejected = result.rejected_llm_items

    assert rejected == []


@pytest.mark.parametrize("scenario", _processable_scenarios(), ids=_processable_ids())
def test_offline_risk_scoring_answer_comments_on_every_factor(scenario):
    result = _run_risk_scoring_offline(scenario)

    comment_ids = _ids(result.factor_commentary, "factor_id")

    assert comment_ids == _ids(result.factors, "factor_id")


# ---------- recommendation ----------


@pytest.mark.parametrize("scenario", _processable_scenarios(), ids=_processable_ids())
def test_offline_recommendation_answer_is_accepted_without_rejections(scenario):
    result = _run_recommendation_offline(scenario)

    rejected = result.rejected_llm_items

    assert rejected == []


@pytest.mark.parametrize("scenario", _decided_by_agents(), ids=_decided_ids())
def test_offline_recommendation_fires_the_expected_gates(scenario):
    result = _run_recommendation_offline(scenario)

    gate_ids = _ids(result.gates_fired, "gate_id")

    assert gate_ids == scenario.expected.gates


@pytest.mark.parametrize("scenario", _decided_by_agents(), ids=_decided_ids())
def test_offline_recommendation_reaches_the_expected_outcome(scenario):
    result = _run_recommendation_offline(scenario)

    outcome = result.outcome

    assert outcome == scenario.expected.outcome


@pytest.mark.parametrize("scenario", _decided_by_agents(), ids=_decided_ids())
def test_offline_recommendation_answer_is_not_overridden(scenario):
    result = _run_recommendation_offline(scenario)

    override_reason = result.override_reason

    assert override_reason is None
