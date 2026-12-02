# ADR-0004: Observability and cost measurement

- **Status:** Accepted
- **Date:** 2026-11-30
- **Source:** [PRD](../PRD.md) sections E.7 and M
- **Amended:** 2026-12-02. No separate LLM call record: the call details live in the attempt event. Cache tokens and cache prices wait for add-on A5.

## Context

The lab requires a trace that shows, for every agent step, what it received, what it produced, how long it took and how many tokens it used. It also needs legible traces for three applications, and a cost and latency analysis based on real runs. Retries must be visible, even though LangGraph discards the state writes of a failed attempt. The rubric must not depend on a SaaS account being available, and CI has no credentials.

## Options

1. **LangSmith only.** It has a good trace-tree UI, but it needs an account and network access, does not work in CI, is hard to unit-test, and its pricing may not know our Foundry deployment name.
2. **Local structured trace only.** It works everywhere and can be tested, but it has no interactive tree for exploring or for screenshots.
3. **Both, with clear roles.**

## Decision

**Option 3: the local trace is the system of record, and LangSmith is an optional drill-down.**

| Layer | Tool | Purpose |
|---|---|---|
| Application logs | stdlib `logging` → console and `data/runtime/app.log` | Process health: startup, configuration, unhandled errors |
| Agent-level events | `TraceRecorder` → SQLite `case_events` | **Authoritative:** one record per attempt with received, produced, duration, tokens, cost and error |
| LLM traces | `@traceable(run_type="llm")` on the gateway → LangSmith; locally, the call details in the attempt event | Prompt and response, usage, stop reason, request ID |
| End-to-end trace | LangGraph run → LangSmith root run with case metadata; local view in `scripts/show_trace.py` and the UI | The whole case as a sequence of steps |

**Captured per LLM call** (in the payload of the attempt's event; each attempt makes one call)

- the deployment, which also decides the price
- input and output tokens (thinking tokens are billed as output)
- cost and duration
- stop reason and request ID
- error type, on a failed attempt

The case records its LLM mode (foundry or fake), so fake runs can be left out of cost figures. Cache-token counts come with add-on A5 (prompt caching); until then they are always zero.

**Cost** comes from our own price table, kept in `Settings` (Claude Opus 5: $5 input and $25 output per million tokens, as of 2026-11-30). Since [ADR-0005](0005-model-selection-and-fallback.md) there is one price set per model (Claude Sonnet 5: $2 and $10), and each call is priced by the deployment that answered it:

`cost = (input×p_in + output×p_out) / 1,000,000`

The cache-write and cache-read terms are added with add-on A5.

We push the computed cost into LangSmith runs, so both views agree.

**Rules for reporting cost and latency**

- Only live Foundry runs count as *measured*.
- Replayed or fake runs are excluded from cost figures.
- A timed-out attempt's tokens are unknown and are reported as unknown.
- Simulated faults use no tokens and take no time.

**Redaction:** `redact_for_export()` masks the name, the date of birth (year only), the license number (last 4 characters) and the street. It applies to console and log output and to LangSmith. The local case store keeps full synthetic payloads as the system of record.

**LangSmith is optional:** it is switched off by default (`LANGSMITH_TRACING=false`). If it is down, a warning is logged and the local trace is unaffected.

## Consequences

**Good**

- The tracing rubric is met with or without a LangSmith account, and in CI.
- Failed attempts and retries are recorded, even though the graph state drops them.
- Cost numbers come from one source and are testable against hand-computed values.

**Costs and limits**

- Two tracing paths to keep consistent.
- The local trace viewer is simpler than LangSmith's UI.
- LangSmith features, such as per-call metadata and input/output hiding hooks, must be verified when Phase 5 wires them in.
