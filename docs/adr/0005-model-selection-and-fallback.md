# ADR-0005: Model selection and fallback

- **Status:** Accepted
- **Date:** 2026-12-01
- **Source:** [PRD](../PRD.md) sections F, K, M.3, M.5, N and R8
- **Amends:** [ADR-0003](0003-deterministic-vs-llm.md) (refusals) and [ADR-0004](0004-observability.md) (price table)
- **Amended:** 2026-12-02. The attempt number comes from one counter, chosen in Phase 5.

## Context

The org has provisioned two models on Microsoft Foundry: Claude Opus 5 ($5 input and $25 output per million tokens) and Claude Sonnet 5 ($2 and $10). Before this decision every agent used Opus 5.

Two things changed:

- **Cost:** Sonnet 5 costs 60% less per token.
- **Availability:** with two deployments, a case no longer has to fail because one deployment is slow, overloaded or out of quota.

In this design the LLM never computes the score, never chooses the allowed outcomes and cannot invent evidence (ADR-0003). A weaker model's mistakes therefore show up as rejected items and thinner explanations, not as wrong decisions. That makes a cheaper model safe to try for most agents.

## Options

**Which model each agent uses**

1. **Opus 5 everywhere.** This gives the best quality, at the highest cost.
2. **Sonnet 5 everywhere.** This is the cheapest, but it puts the judgment-heavy recommendation step on the smaller model before we have evidence it copes.
3. **Hybrid.** Sonnet 5 for the extraction and explanation work, and Opus 5 for the final recommendation.

**How to fall back to the other model**

1. **The SDK's client-side refusal-fallback middleware.** It only covers refusals, and it adds a second retry layer that LangGraph cannot see.
2. **A loop over models inside the LLM gateway.** This is a second retry mechanism, and its attempts would be hidden from the trace.
3. **Duplicate fallback nodes in the graph.** This doubles the graph for no gain.
4. **Inside the existing LangGraph retry.** The node picks the model from its attempt number, and the last attempt uses the other model.

## Decision

**Hybrid models (option 3) with fallback on the last attempt (option 4).**

| Agent | Primary model | Fallback model | Effort |
|---|---|---|---|
| Intake | Sonnet 5 | Opus 5 | low |
| Enrichment | Sonnet 5 | Opus 5 | low |
| Risk scoring | Sonnet 5 | Opus 5 | medium |
| Recommendation | Opus 5 | Sonnet 5 | medium |

- **Fallback rule:** with `max_attempts = 3`, attempts 1 and 2 use the agent's primary model, and attempt 3 uses the other one. The node reads its attempt number from one counter: LangGraph's `execution_info.node_attempt` if Phase 5 confirms it works, otherwise the trace recorder's own count, never both (R3).
- **Which failures fall back:** only retryable errors. These are timeouts, rate limits (each deployment has its own quota), 5xx and connection failures, and truncated or schema-invalid output.
- **Which failures do not fall back:**
  - *Refusals* still escalate to a human after one attempt (`MODEL_REFUSAL`). A refusal on an underwriting case is worth a human look, and REFER is the safe outcome.
  - *Configuration errors* (bad credentials or deployment name) escalate immediately, because they are bugs to fix, not outages.
- **Nothing is switched silently:** every attempt records the deployment it called, with its tokens and cost, in the event log and in LangSmith. The system decision records which model produced each agent's output.
- **Settings:**
  - `opus_deployment` and `sonnet_deployment` hold the two Foundry deployment names.
  - `model_intake`, `model_enrichment`, `model_risk_scoring` and `model_recommendation` are each `"sonnet"` or `"opus"`. The fallback is always the other model.
  - The prices are held per model, and each call is priced by the deployment that answered it.
- **The mix can still change:** a model-selection eval runs the full benchmark once with every agent on Sonnet 5 and once with every agent on Opus 5. An agent changes model only with the owner's approval, through its `model_*` setting.

## Consequences

**Good**

- A typical case drops from about $0.41 to about $0.26, an estimated saving of around 37%. Latency should also drop, because Sonnet is faster.
- A single deployment's outage, slowness or quota exhaustion no longer fails a case.
- There is still one retry mechanism (LangGraph `RetryPolicy`), and the attempt counts in the trace are honest.
- The Opus/Sonnet comparison feeds the lab's cost and latency analysis directly.

**Costs and limits**

- Every agent's prompt must work on both models, so each prompt is checked once on its fallback model.
- When Sonnet falls back to Opus, that attempt costs more.
- The cost module needs two price tables instead of one.
- The project spending cap stays at $350 (M.5). It is sized as if every agent used Opus 5, so it still holds if the eval moves agents back to Opus.
