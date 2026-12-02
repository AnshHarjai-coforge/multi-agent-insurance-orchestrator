# ADR-0001: State and memory design

- **Status:** Accepted
- **Date:** 2026-11-30
- **Source:** [PRD](../PRD.md) sections E.2 and G
- **Amended:** 2026-12-02. The state holds only the agent results, the escalation and the decision; issues, run summaries, errors and status are not copied into it. Write-once is the only custom reducer.

## Context

Four agents (intake, enrichment, risk scoring and recommendation) process one insurance application in sequence. Later agents need the results of earlier ones. Recommendation, for example, needs the intake facts, the enrichment conflicts *and* the risk score together.

We must decide, before writing any orchestration code, how that data moves between agents and where it is kept. The design has to meet these needs:

- Each agent can be unit-tested on its own, with a hard-coded input.
- One complete, auditable record of everything that happened to a case.
- No agent can change another agent's results, by accident or otherwise.
- A bad result is caught at the next step, not three agents later.
- Cases never see each other's data.

## Options

| | Shared state (blackboard) | Message passing | Hybrid |
|---|---|---|---|
| How it works | Every agent reads from and writes to one shared case record | Each agent's output is passed directly as the next agent's input; there is no store | Agents are pure functions: typed inputs in, one typed output out. The orchestrator stores each output in an **owned, write-once slot** of one case record |
| Good | One place to see everything; easy to audit | Explicit contracts; each agent is trivial to test | Explicit contracts **and** one auditable record; it is how LangGraph state already works |
| Bad | Hidden coupling: any agent can read or overwrite anything | Later agents need data from several earlier ones, so every payload grows or gets passed along by hand; there is no single record to audit | Ownership has to be enforced; we enforce it with write-once slots and node adapters that write only their own keys |

## Decision

**We use the hybrid.**

**1. Agents are pure functions.** Each agent takes only what it uses and returns one Pydantic model. For example: `risk_scoring_agent(intake, enrichment, policy, llm) -> RiskAssessment`. Agents never import LangGraph, Streamlit, SQLite or the Foundry client. This is the message-passing half: the contracts are explicit, and a unit test needs no orchestrator.

**2. The orchestrator keeps one case record.** The LangGraph state (`CaseState`) holds the case. A thin *node adapter* around each agent does three things:

- reads the agent's inputs from the record
- calls the agent
- writes the result into that agent's own slot

This is the shared-state half: one record holds the whole case.

**3. Every field has exactly one writer:**

| Field | Holds | Written only by | Read by | Update rule |
|---|---|---|---|---|
| `case_id`, `application_id`, `scenario_id`, `submitted_at` | identifiers | service (input) | all | set once |
| `application_raw` | the submitted JSON | service (input) | intake, evidence validator | set once |
| `intake` | `IntakeResult` | intake node | enrichment, risk, recommendation, UI | **write-once** |
| `enrichment` | `EnrichmentResult` | enrichment node | risk, recommendation, UI | write-once |
| `risk` | `RiskAssessment` | risk_scoring node | recommendation, UI | write-once |
| `recommendation` | `Recommendation` | recommendation node | record_decision, UI | write-once |
| `escalation` | `Escalation`: failed agent, error type, attempts and reason codes | the error handler (agent failure) or the escalate node (invalid input); only one of them runs for a case | record_decision, UI | write-once |
| `system_decision` | `SystemDecision` | record_decision node | case store, UI | write-once |

What the record deliberately does not hold, because it is already kept somewhere else:

- **Issues** stay inside the intake and enrichment results, next to the conflicts and data gaps. Recommendation reads them there.
- **Attempts, durations, tokens and cost** are in the event log (point 6). The UI and the cost report read them there.
- **Progress** is shown by which slots are filled. The case store keeps a status of `RUNNING` or `DECIDED`, which is enough to spot a crashed run.

- **Write-once:** a slot that is already set cannot receive a different value. A small reducer, the only custom one, raises `StateOwnershipError`, so an accidental overwrite becomes a loud bug instead of a silent one.
- **Own keys only:** each adapter returns only its own keys. An integration test checks which keys each node writes.

**4. State is validated at every hand-off.** The record holds plain JSON-compatible dicts (`model_dump(mode="json")`). Each hand-off works in three steps:

1. **Read:** the adapter rebuilds the typed input with `Model.model_validate(...)`. We parse the input rather than trust it.
2. **Call:** the agent returns a typed model.
3. **Write:** the adapter dumps that model into the slot.

A malformed slot therefore fails at the very next boundary. Plain dicts also keep the state easy to save and inspect.

**5. Cases are isolated.**

- Each case gets its own graph run, its own `RunContext` (LLM client, sources, policy, settings) and its own trace recorder.
- There is no module-level mutable state.
- Prompts are built only from this case's slots, and lookups are keyed only by this case's identifiers.
- Evidence is validated against this case's own source snapshots.
- A test runs two cases at once and checks that no events or snapshots cross over.

**6. What is remembered, and what deliberately is not:**

| Kept | Where | Why |
|---|---|---|
| The final case record | SQLite `cases` table | Results for the UI, scripts and audit |
| Every event, including **failed attempts** | SQLite `case_events` table (append-only) | LangGraph discards the writes of a failed attempt, so retries would otherwise leave no trace |

| Not kept | Why |
|---|---|
| A LangGraph checkpointer | A checkpointer saves state after every step so a run can pause and resume. The baseline never pauses, and a crashed run can simply be re-submitted. It is added with the optional human-review add-on (A1), which needs it. |
| Memory across cases | Each underwriting decision must depend only on its own application. That is fair and keeps cases isolated. |
| Clients and connections in state | They live in the `RunContext`, which is never saved. |

## Consequences

**Good**

- Each agent is unit-tested with plain inputs and a fake LLM, with no graph involved.
- One record shows the whole case: what each agent produced, all issues, errors and the final decision.
- Ownership is enforced by code and tests, not just by convention.
- Bad data is caught at the next boundary.
- The orchestrator could be replaced (for example by a plain sequential runner) without touching the agents.

**Costs and limits**

- Each adapter is a little extra code (validate, call, dump), and the write-once reducer is a small custom piece we must test.
- The data is validated twice, once when written and again when read. That is cheap and deliberate.
- A crashed run cannot be resumed until add-on A1 brings a checkpointer. The case is left as incomplete and is re-submitted.
- Attempt history lives outside the graph state, in the event log, so the full picture of a case needs both the record and its events.
