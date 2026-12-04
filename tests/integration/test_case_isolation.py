"""Two cases running at once never mix events, results or records (ADR-0001 point 5)."""

import threading
from concurrent.futures import ThreadPoolExecutor

from src.service.case_service import get_case_events, submit_case
from tests.helpers import (
    FIXED_TIME,
    FixedClock,
    load_scenario_raw,
    make_components,
    make_settings,
    offline_llm,
)

# SCN-01 (approved) and SCN-04 (referred) each make four LLM calls, one per agent.
FIRST = "SCN-01"
SECOND = "SCN-04"


class _MeetingLLMClient:
    """Answers from a scenario's offline answers, but only once the other case's
    client has reached the same call.

    Both cases wait at a shared barrier before every call, so they move through
    their agents in step and are certainly running at the same time. A case
    that waits 10 seconds alone breaks the barrier and fails the test.
    """

    def __init__(self, scenario_id, barrier):
        self.inner = offline_llm(scenario_id)
        self.barrier = barrier

    def complete(self, agent, deployment, effort, system, user, output_type):
        self.barrier.wait()
        return self.inner.complete(agent, deployment, effort, system, user, output_type)


def _submit(components, scenario_id, llm):
    """Submit a scenario's application with the given client; return the case."""
    return submit_case(
        load_scenario_raw(scenario_id),
        scenario_id,
        llm,
        components,
        make_settings(),
        FixedClock([FIXED_TIME] * 50),
    )


def _run_alone(tmp_path, scenario_id):
    """Run one scenario on its own store; return the case and its events."""
    components = make_components(tmp_path / f"alone-{scenario_id}")
    record = _submit(components, scenario_id, offline_llm(scenario_id))
    return record, get_case_events(components.store, record.case_id)


def _run_both_at_once(tmp_path):
    """Run FIRST and SECOND at once on one shared store, on two threads.

    Returns {scenario_id: [case, events]}.
    """
    components = make_components(tmp_path / "shared")
    barrier = threading.Barrier(2, timeout=10)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(
            _submit, components, FIRST, _MeetingLLMClient(FIRST, barrier)
        )
        second = pool.submit(
            _submit, components, SECOND, _MeetingLLMClient(SECOND, barrier)
        )
        first_record = first.result()
        second_record = second.result()
    return {
        FIRST: [first_record, get_case_events(components.store, first_record.case_id)],
        SECOND: [
            second_record,
            get_case_events(components.store, second_record.case_id),
        ],
    }


def _timeline(events):
    """Return [seq, type, agent, attempt] for each event: the case's own story."""
    timeline = []
    for event in events:
        timeline.append([event.seq, event.type, event.agent, event.attempt])
    return timeline


def _payloads(events):
    """Return the payload of each event, in order."""
    payloads = []
    for event in events:
        payloads.append(event.payload)
    return payloads


# ---------- results ----------


def test_two_cases_at_once_first_final_state_matches_a_run_alone(tmp_path):
    alone, _ = _run_alone(tmp_path, FIRST)

    both = _run_both_at_once(tmp_path)

    assert both[FIRST][0].final_state == alone.final_state


def test_two_cases_at_once_second_final_state_matches_a_run_alone(tmp_path):
    alone, _ = _run_alone(tmp_path, SECOND)

    both = _run_both_at_once(tmp_path)

    assert both[SECOND][0].final_state == alone.final_state


# ---------- events ----------


def test_two_cases_at_once_first_timeline_matches_a_run_alone(tmp_path):
    _, alone_events = _run_alone(tmp_path, FIRST)

    both = _run_both_at_once(tmp_path)

    assert _timeline(both[FIRST][1]) == _timeline(alone_events)


def test_two_cases_at_once_second_timeline_matches_a_run_alone(tmp_path):
    _, alone_events = _run_alone(tmp_path, SECOND)

    both = _run_both_at_once(tmp_path)

    assert _timeline(both[SECOND][1]) == _timeline(alone_events)


def test_two_cases_at_once_first_event_payloads_match_a_run_alone(tmp_path):
    # The payloads hold what each agent received and produced, including the
    # records (snapshots) Enrichment looked up.
    _, alone_events = _run_alone(tmp_path, FIRST)

    both = _run_both_at_once(tmp_path)

    assert _payloads(both[FIRST][1]) == _payloads(alone_events)


def test_two_cases_at_once_second_event_payloads_match_a_run_alone(tmp_path):
    _, alone_events = _run_alone(tmp_path, SECOND)

    both = _run_both_at_once(tmp_path)

    assert _payloads(both[SECOND][1]) == _payloads(alone_events)
