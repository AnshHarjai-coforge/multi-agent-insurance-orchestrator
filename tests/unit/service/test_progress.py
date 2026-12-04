from src.schemas.common import AgentName
from src.schemas.trace import CaseEvent, EventType, TraceRow
from src.service.progress import (
    agent_key_results,
    agent_progress,
    escalation_line,
    key_result,
)
from tests.helpers import (
    FIXED_TIME,
    make_enrichment_result,
    make_failure_escalation,
    make_intake_result,
    make_recommendation,
    make_risk_assessment,
)

MAX_ATTEMPTS = 3


def _row(
    agent=AgentName.INTAKE,
    attempt=1,
    status="succeeded",
    duration_ms=1_000,
    deployment="claude-sonnet-5",
    input_tokens=100,
    output_tokens=10,
    cost_usd=0.01,
    retryable=None,
):
    """Return one trace row; by default a succeeded first Intake attempt."""
    return TraceRow(
        agent=agent,
        attempt=attempt,
        status=status,
        started_at=FIXED_TIME,
        duration_ms=duration_ms,
        deployment=deployment,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost_usd,
        llm_duration_ms=None,
        error_type=None,
        retryable=retryable,
    )


def _timeout(attempt, deployment="claude-sonnet-5"):
    """Return a failed Risk scoring attempt that timed out: no tokens, no cost."""
    return _row(
        AgentName.RISK_SCORING,
        attempt,
        "failed",
        0,
        deployment,
        None,
        None,
        None,
        True,
    )


def _refusal(attempt):
    """Return a failed Risk scoring attempt the model refused: never retried."""
    return _row(AgentName.RISK_SCORING, attempt, "failed", retryable=False)


def _skipped(agent):
    """Return the row of an agent that never ran."""
    return _row(agent, None, "skipped", None, None, None, None, None)


def _progress_of(rows, agent, finished=True):
    """Return the progress entry of one agent, with 3 attempts allowed."""
    for progress in agent_progress(rows, finished, MAX_ATTEMPTS):
        if progress.agent == agent:
            return progress
    raise AssertionError(f"no progress entry for {agent}")


# ---------- agent_progress: status ----------


def test_agent_progress_names_all_four_agents_in_pipeline_order():
    progress = agent_progress([], False, MAX_ATTEMPTS)

    agents = []
    for entry in progress:
        agents.append(entry.agent)
    assert agents == list(AgentName)


def test_agent_progress_agent_with_no_rows_is_pending():
    progress = _progress_of([], AgentName.INTAKE, finished=False)

    assert progress.status == "pending"


def test_agent_progress_unfinished_first_attempt_is_running():
    rows = [_row(status="unfinished", duration_ms=None)]

    progress = _progress_of(rows, AgentName.INTAKE, finished=False)

    assert progress.status == "running"


def test_agent_progress_unfinished_later_attempt_is_retrying():
    rows = [_timeout(1), _row(AgentName.RISK_SCORING, 2, "unfinished", None)]

    progress = _progress_of(rows, AgentName.RISK_SCORING, finished=False)

    assert progress.status == "retrying"


def test_agent_progress_failed_attempt_while_the_case_runs_is_retrying():
    progress = _progress_of([_timeout(1)], AgentName.RISK_SCORING, finished=False)

    assert progress.status == "retrying"


def test_agent_progress_failed_last_allowed_attempt_while_the_case_runs_is_failed():
    rows = [_timeout(1), _timeout(2), _timeout(3, "claude-opus-5")]

    progress = _progress_of(rows, AgentName.RISK_SCORING, finished=False)

    assert progress.status == "failed"


def test_agent_progress_attempt_that_cannot_be_retried_while_the_case_runs_is_failed():
    progress = _progress_of([_refusal(1)], AgentName.RISK_SCORING, finished=False)

    assert progress.status == "failed"


def test_agent_progress_failed_attempt_in_a_finished_case_is_failed():
    rows = [_timeout(1), _timeout(2), _timeout(3, "claude-opus-5")]

    progress = _progress_of(rows, AgentName.RISK_SCORING)

    assert progress.status == "failed"


def test_agent_progress_succeeded_last_attempt_is_succeeded():
    rows = [_timeout(1), _row(AgentName.RISK_SCORING, 2)]

    progress = _progress_of(rows, AgentName.RISK_SCORING)

    assert progress.status == "succeeded"


def test_agent_progress_skipped_agent_is_skipped():
    rows = [_skipped(AgentName.RECOMMENDATION)]

    progress = _progress_of(rows, AgentName.RECOMMENDATION)

    assert progress.status == "skipped"


# ---------- agent_progress: figures ----------


def test_agent_progress_counts_the_attempts_started():
    rows = [_timeout(1), _timeout(2), _row(AgentName.RISK_SCORING, 3)]

    progress = _progress_of(rows, AgentName.RISK_SCORING)

    assert progress.attempts == 3


def test_agent_progress_skipped_agent_made_no_attempts():
    rows = [_skipped(AgentName.RECOMMENDATION)]

    progress = _progress_of(rows, AgentName.RECOMMENDATION)

    assert progress.attempts == 0


def test_agent_progress_adds_up_the_time_of_every_finished_attempt():
    rows = [
        _row(AgentName.RISK_SCORING, 1, "failed", 2_000),
        _row(AgentName.RISK_SCORING, 2, "succeeded", 3_000),
    ]

    progress = _progress_of(rows, AgentName.RISK_SCORING)

    assert progress.duration_ms == 5_000


def test_agent_progress_keeps_the_latest_attempts_deployment():
    rows = [_timeout(1), _timeout(2), _row(AgentName.RISK_SCORING, 3, deployment="o5")]

    progress = _progress_of(rows, AgentName.RISK_SCORING)

    assert progress.deployment == "o5"


def test_agent_progress_adds_up_the_known_input_tokens():
    rows = [_timeout(1), _row(AgentName.RISK_SCORING, 2, input_tokens=500)]

    progress = _progress_of(rows, AgentName.RISK_SCORING)

    assert progress.input_tokens == 500


def test_agent_progress_adds_up_the_known_cost():
    rows = [
        _row(AgentName.RISK_SCORING, 1, "failed", cost_usd=0.25),
        _row(AgentName.RISK_SCORING, 2, cost_usd=0.5),
    ]

    progress = _progress_of(rows, AgentName.RISK_SCORING)

    assert progress.cost_usd == 0.75


# ---------- key_result ----------


def test_key_result_intake_gives_processability_and_issue_count():
    slot = make_intake_result().model_dump(mode="json")

    line = key_result(AgentName.INTAKE, slot)

    assert line == "PARTIAL · 1 issue"


def test_key_result_enrichment_gives_finding_and_conflict_counts():
    slot = make_enrichment_result().model_dump(mode="json")

    line = key_result(AgentName.ENRICHMENT, slot)

    assert line == "0 findings · 1 conflict"


def test_key_result_risk_scoring_gives_score_and_band():
    slot = make_risk_assessment().model_dump(mode="json")

    line = key_result(AgentName.RISK_SCORING, slot)

    assert line == "Score 32 · APPROVE band"


def test_key_result_recommendation_gives_outcome_and_fired_gates():
    slot = make_recommendation().model_dump(mode="json")

    line = key_result(AgentName.RECOMMENDATION, slot)

    assert line == "REFER · G3"


def test_key_result_recommendation_without_gates_gives_the_outcome_alone():
    recommendation = make_recommendation()
    recommendation.gates_fired = []
    slot = recommendation.model_dump(mode="json")

    line = key_result(AgentName.RECOMMENDATION, slot)

    assert line == "REFER"


def test_key_result_empty_slot_says_no_result():
    line = key_result(AgentName.RISK_SCORING, {})

    assert line == "no result"


# ---------- escalation_line ----------


def test_escalation_line_agent_failure_names_agent_error_and_attempts():
    escalation = make_failure_escalation().model_dump(mode="json")

    line = escalation_line(escalation)

    assert line == "PIPELINE_FAILURE: risk_scoring failed (timeout) after 3 attempts"


def test_escalation_line_unusable_application_gives_the_reason_code():
    escalation = {
        "reason_code": "INVALID_APPLICATION",
        "failed_agent": None,
        "error_type": None,
        "attempts": None,
    }

    line = escalation_line(escalation)

    assert line == "INVALID_APPLICATION"


def test_escalation_line_case_saved_before_phase_8_gives_the_reason_code():
    # Cases saved before Phase 8 hold only the reason code.
    line = escalation_line({"reason_code": "PIPELINE_FAILURE"})

    assert line == "PIPELINE_FAILURE"


# ---------- agent_key_results ----------


def _succeeded(agent, slot):
    """Return the succeeded event of an agent's attempt that produced slot."""
    return CaseEvent(
        case_id="C-1",
        seq=1,
        type=EventType.ATTEMPT_SUCCEEDED,
        agent=agent,
        attempt=1,
        ts=FIXED_TIME,
        payload={"produced": {agent: slot}},
    )


def test_agent_key_results_reads_each_succeeded_agents_produced_slot():
    slot = make_risk_assessment().model_dump(mode="json")

    results = agent_key_results([_succeeded(AgentName.RISK_SCORING, slot)])

    assert results[AgentName.RISK_SCORING] == "Score 32 · APPROVE band"


def test_agent_key_results_agent_without_a_success_has_no_result():
    slot = make_risk_assessment().model_dump(mode="json")

    results = agent_key_results([_succeeded(AgentName.RISK_SCORING, slot)])

    assert results[AgentName.RECOMMENDATION] == "no result"
