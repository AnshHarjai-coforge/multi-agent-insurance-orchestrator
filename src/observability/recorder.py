"""The trace recorder: writes each step of a case to the case_events table (ADR-0004).

The local trace is the system of record. It keeps failed attempts, which LangGraph
drops from the state, and it works with or without LangSmith.
"""

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any

from pydantic import JsonValue

from src.config import Settings
from src.llm.client import LLMResult
from src.llm.cost import call_cost_usd
from src.llm.errors import NonRetryableError, RetryableError, error_type_of
from src.schemas.common import AgentName
from src.schemas.trace import CaseEvent, EventType

logger = logging.getLogger(__name__)


class TraceRecorder:
    """Records the events of one case, numbered 1, 2, 3 ... in the order they happen.

    One recorder serves one case, so its event numbers never mix with another
    case's. It does not count attempts: the node passes LangGraph's attempt number, and
    the recorder only remembers the latest one per agent.
    """

    def __init__(
        self,
        save_event: Callable[[CaseEvent], None],
        case_id: str,
        settings: Settings,
        clock: Callable[[], datetime],
        listener: Callable[[CaseEvent], None] | None = None,
    ) -> None:
        """Keep where to save events, which case this is, the prices and the clock.

        save_event is the case store's append_event in a real run. It is passed
        in as a function because this layer may not import the storage layer.
        listener, when given, hears each event once it is saved; the app uses it
        to show progress live, failed attempts included (PRD L).
        """
        self.save_event = save_event
        self.case_id = case_id
        self.settings = settings
        # Passed in, so tests can fix the time.
        self.clock = clock
        self.listener = listener
        self.last_seq = 0
        # The error handler reads these: LangGraph's NodeError carries no
        # attempt number.
        self.last_attempts: dict[AgentName, int] = {}

    def record(
        self,
        event_type: EventType,
        agent: AgentName | None,
        attempt: int | None,
        payload: dict[str, JsonValue],
    ) -> None:
        """Store one event as the next in the case's timeline, and log one line.

        The log line names the event but never holds its payload, so no case data
        reaches the console or the log file.
        """
        self.last_seq = self.last_seq + 1
        event = CaseEvent(
            case_id=self.case_id,
            seq=self.last_seq,
            type=event_type,
            agent=agent,
            attempt=attempt,
            ts=self.clock(),
            payload=payload,
        )
        self.save_event(event)
        # Only after the save, so whatever the listener shows is already stored.
        if self.listener is not None:
            self.tell_listener(self.listener, event)
        logger.info(
            "case %s event %s %s agent=%s attempt=%s",
            self.case_id,
            self.last_seq,
            event_type,
            agent,
            attempt,
        )

    def tell_listener(
        self, listener: Callable[[CaseEvent], None], event: CaseEvent
    ) -> None:
        """Pass a saved event to the listener; a failure there only gets logged.

        The listener only shows progress, and it runs inside an agent's node. An
        error reaching LangGraph would fail the attempt: a billed call retried,
        or an attempt left unfinished. So the display can never change the run.
        """
        try:
            listener(event)
        # Any error at all, because the listener is display code we cannot list
        # the failures of.
        except Exception as error:
            # Only the error's type: its message may hold case data (a
            # validation error quotes the values it rejected).
            logger.error(
                "case %s event %s: the progress listener failed with %s",
                self.case_id,
                event.seq,
                type(error).__name__,
            )

    def case_submitted(self) -> None:
        """Record that the case was created and is about to run."""
        self.record(EventType.CASE_SUBMITTED, None, None, {})

    def attempt_started(
        self, agent: AgentName, attempt: int, received: dict[str, JsonValue]
    ) -> None:
        """Record that an agent attempt began, with what the agent received."""
        self.last_attempts[agent] = attempt
        self.record(EventType.ATTEMPT_STARTED, agent, attempt, {"received": received})

    def attempt_succeeded(
        self,
        agent: AgentName,
        attempt: int,
        produced: dict[str, JsonValue],
        call: LLMResult[Any] | None,
    ) -> None:
        """Record what an agent produced, and its LLM call's details if it made one.

        call is None when the agent skipped its LLM call (for example an
        unprocessable application), so there is no deployment, token or cost.
        """
        payload: dict[str, JsonValue] = {"produced": produced}
        if call is not None:
            payload["deployment"] = call.deployment
            payload["input_tokens"] = call.input_tokens
            payload["output_tokens"] = call.output_tokens
            payload["cost_usd"] = call_cost_usd(
                self.settings, call.deployment, call.input_tokens, call.output_tokens
            )
            # Only the model call's time; the whole attempt's time is the gap
            # between this event and its attempt_started event.
            payload["llm_duration_ms"] = call.duration_ms
            payload["stop_reason"] = call.stop_reason
            payload["request_id"] = call.request_id
            # The model's answer before Python's checks, still labelled (ADR-0006),
            # so a live run can become the offline answers fake mode replays.
            payload["llm_output"] = call.output.model_dump(mode="json")
        self.record(EventType.ATTEMPT_SUCCEEDED, agent, attempt, payload)

    def attempt_failed(
        self,
        agent: AgentName,
        attempt: int,
        deployment: str,
        error: Exception,
        call: LLMResult[Any] | None,
    ) -> None:
        """Record why an agent attempt failed, and what it cost.

        call is the attempt's LLM call when it succeeded before a later step
        failed; it was billed, so its tokens and cost are recorded. Otherwise the
        tokens come from the error (None when unknown).
        """
        self.record(
            EventType.ATTEMPT_FAILED,
            agent,
            attempt,
            failure_payload(self.settings, deployment, error, call),
        )

    def last_attempt(self, agent: AgentName) -> int:
        """Return the number of the agent's latest started attempt.

        The error handler reads it to say how many attempts a failed agent made,
        because LangGraph does not hand that number to the handler. The number
        itself is LangGraph's node_attempt, kept as it was passed in (R3).

        Raises:
            KeyError: the agent never started an attempt in this case.
        """
        if agent not in self.last_attempts:
            raise KeyError(f"{agent} never started an attempt")
        return self.last_attempts[agent]

    def agent_skipped(self, agent: AgentName) -> None:
        """Record that an agent never ran, because the case escalated before it."""
        self.record(EventType.AGENT_SKIPPED, agent, None, {})

    def case_escalated(self, escalation: dict[str, JsonValue]) -> None:
        """Record that the case went to a human, with the escalation slot."""
        self.record(EventType.CASE_ESCALATED, None, None, {"escalation": escalation})

    def case_decided(self, system_decision: dict[str, JsonValue]) -> None:
        """Record the case's final decision, with the system_decision slot."""
        payload: dict[str, JsonValue] = {"system_decision": system_decision}
        self.record(EventType.CASE_DECIDED, None, None, payload)


def failure_payload(
    settings: Settings,
    deployment: str,
    error: Exception,
    call: LLMResult[Any] | None,
) -> dict[str, JsonValue]:
    """Describe a failed attempt: error type, retryable or not, tokens and cost.

    Our LLM errors carry an error type and the tokens that were still billed. Any
    other exception is a bug in our code, recorded as "unexpected". The deployment
    is the one the attempt called, or was set to call when it failed before any
    call. The cost is None when the tokens are unknown (a timeout), so it is
    never guessed.
    """
    input_tokens = None
    output_tokens = None
    if isinstance(error, RetryableError) or isinstance(error, NonRetryableError):
        input_tokens = error.input_tokens
        output_tokens = error.output_tokens
    if call is not None:
        deployment = call.deployment
        input_tokens = call.input_tokens
        output_tokens = call.output_tokens
    cost_usd = None
    if input_tokens is not None and output_tokens is not None:
        cost_usd = call_cost_usd(settings, deployment, input_tokens, output_tokens)
    return {
        "error_type": error_type_of(error),
        "retryable": isinstance(error, RetryableError),
        "message": str(error),
        "deployment": deployment,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost_usd": cost_usd,
    }
