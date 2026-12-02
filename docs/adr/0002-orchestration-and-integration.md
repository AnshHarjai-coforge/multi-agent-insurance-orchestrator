# ADR-0002: Orchestration and integration

- **Status:** Accepted
- **Date:** 2026-11-30
- **Source:** [PRD](../PRD.md) sections E.1, E.3, E.4, E.5 and J
- **Amended:** 2026-12-02. Seven event types instead of twelve; the LLM call details live in the attempt event.

## Context

Something has to decide which agent runs next and what happens when one fails. The case also has to reach the agents from a user interface and from scripts. Results have to be stored so they can be viewed and audited later. The steps are known in advance: intake, enrichment, risk scoring, then recommendation, with an escalation path.

## Options

**Who orchestrates**

| | Centralized LangGraph workflow | API-driven (FastAPI in front of LangGraph) | Event-driven (a queue and a worker per stage) |
|---|---|---|---|
| Good | Simple to debug; one trace tree; retries, error handlers and state built in | A real service boundary; async submission | Each stage scales and fails independently |
| Bad | The UI waits while a case runs; one process | A second process; status needs polling or webhooks | Two orchestrators unless carefully scoped; broker infrastructure; hard to trace |

**How the UI reaches the pipeline**

| | Streamlit → service module → LangGraph | Streamlit → FastAPI → LangGraph |
|---|---|---|
| Processes | 1 | 2 or more |
| Boundary | Typed Python functions | HTTP + JSON |
| Cost | Low | Deployment, serialization, two logs |

**Sync or async:** async nodes (LangGraph timeouts only apply to async nodes) or plain synchronous functions (with per-call timeouts from the SDK client).

## Decision

**1. LangGraph is the only orchestrator.**

- One fixed graph runs the agents in sequence, with conditional routing.
- Each agent node gets a `RetryPolicy` (to retry) and an `error_handler` (to escalate).
- LangGraph is the only component that decides *which agent runs next*. Queues, workers and APIs only decide *when* and *from where* a case runs. They all call the same `submit_case()` function, so there is never a second orchestration path.

**2. The service module is the boundary.**

- Streamlit and the scripts call plain functions in `src/service/case_service.py`:
  - `validate_application_payload`
  - `submit_case`
  - `get_case`, `list_cases` and `get_case_events`
  - `build_cost_report`
- There is no HTTP API in the baseline. FastAPI (202 Accepted + polling) is optional add-on A2, built as a thin adapter over the same functions.

**3. Execution is synchronous.**

- Nodes are plain functions, so the code stays simple to read and test.
- Each LLM call has a timeout set on the SDK client. A timeout raises an error that is mapped and retried.
- Streamlit shows live progress through a listener on the trace recorder.
- `scripts/run_batch.py` runs several cases on a small, fixed number of threads to measure throughput.
- Asynchronous work at the system level (human-review pauses, a job queue) belongs to the add-ons.

**4. Persistence is a SQLite case store with no checkpointer.**

- One file, `data/runtime/underwriting.sqlite`, holds two tables:
  - `cases`: one row per case, with its final state and a status of `RUNNING` or `DECIDED`.
  - `case_events`: an append-only timeline.
- The event log is the baseline's only event-driven element. It is the audit history, the source for UI status, and the seam a future webhook or queue would read.
- A LangGraph checkpointer is left out until add-on A1 needs it (see ADR-0001).

**5. Events and identifiers follow one contract.**

- Every event row has `event_id`, `case_id`, `seq`, `type`, `agent`, `attempt`, `ts` and `payload`.
- Event types (seven):
  - `case.submitted`
  - `agent.attempt_started`, `agent.attempt_succeeded`, `agent.attempt_failed`, `agent.skipped`
  - `case.escalated`, `case.decided`
- Each attempt makes exactly one LLM call, so the call's details (deployment, tokens, cost, stop reason, request ID) go into the payload of the attempt's event. Gate and evidence results are saved in the case's final state, so they need no events.
- Identifiers form a hierarchy:
  - `application_id` comes from the payload, and the same application may be submitted more than once.
  - `case_id` identifies one submission, which runs once, so it is also the run ID.
  - `attempt` counts the tries for each agent.

## Consequences

**Good**

- One process, one orchestrator, one trace tree. This is easy to run, debug and explain.
- The UI and scripts share one tested entry point.
- An HTTP API, a queue or webhooks can be added later without touching the graph or the agents.

**Costs and limits**

- The Streamlit session is busy while a case runs (tens of seconds to minutes). Live progress softens this, and the queue add-on (A3) is the upgrade path.
- No horizontal scaling and no independent scaling per stage. That is acceptable for a prototype.
- A crashed run cannot be resumed; it is re-submitted (ADR-0001).
