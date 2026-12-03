# ADR-0003: Deterministic code vs the LLM

- **Status:** Accepted
- **Date:** 2026-11-30
- **Source:** [PRD](../PRD.md) sections E.6, F and R8
- **Amended:** 2026-12-02. A disallowed outcome is always overridden to REFER. A claim with any failed evidence reference counts as unverified.

## Context

Each agent must use an LLM for its reasoning step. Some decisions in underwriting must be reproducible, testable and impossible to manipulate. Examples are the risk score, which outcomes are allowed, and whether a piece of evidence really exists. An LLM can misread, invent a citation, or be influenced by text the applicant wrote, such as a prompt injection. We need a clear rule for which work goes to Python and which to Claude.

## Options

1. **The LLM decides everything.** This is flexible, but not reproducible, not testable, and open to fabrication and prompt injection.
2. **Pure rules, no LLM.** This is reproducible, but it cannot read free text or explain nuance, and it fails the lab's requirement that each agent uses an LLM.
3. **Split by responsibility.** Python decides; Claude interprets and explains, inside limits that Python enforces.

## Decision

**Option 3: Python decides; Claude interprets and explains.**

Anything that changes the score, the allowed outcomes, or whether evidence counts is deterministic, versioned and unit-tested. Claude's output is always a schema-validated *proposal*, which Python accepts, downgrades or rejects. Each of those actions is recorded and visible.

| Operation | Owner |
|---|---|
| Schema, types, formats, required fields, normalization | Python |
| Age, tenure and date-window arithmetic | Python |
| Reading the applicant's free-text statement | Claude |
| Choosing and running source lookups | Python |
| Detecting conflicts between disclosures and records | Python |
| Explaining conflicts, relevance and non-obvious implications | Claude |
| Score, risk factors, bands and knockouts (TOML rule table) | Python |
| Explaining the score; contextual considerations | Claude (cannot change the number) |
| Decision gates and the allowed outcomes | Python |
| Choosing the outcome inside the allowed set; rationale; reviewer checklist | Claude (may only move towards REFER) |
| Whether evidence exists, belongs to this case and matches | Python |

**How each agent applies this**

- Each agent runs its deterministic steps, makes **one** structured LLM call (`messages.create` with `output_config.format` built from a Pydantic model), and then runs **post-LLM checks** in Python:

  | Agent | Post-LLM checks |
  |---|---|
  | Intake | Quotes must appear verbatim in the statement. Deterministic facts win over interpreted ones. |
  | Enrichment | Every evidence reference is validated; one invalid reference makes a finding `UNVERIFIED`, and the problem is kept as a text line. The LLM cannot resolve a conflict. |
  | Risk scoring | The LLM's schema has **no score field**. Unknown factor IDs are dropped and recorded. |
  | Recommendation | An outcome outside the allowed set is overridden to REFER. APPROVE or DENY without verified evidence is downgraded to REFER. |

- LLM-facing models are kept simple (strings, enums, lists). Constraints are enforced afterwards in Python.
- Business problems (missing data, conflicts, unverified evidence) are *data*. Only technical failures raise exceptions.
- Applicant free text is wrapped in tags and labelled as untrusted. The gates make prompt injection unable to force an outcome.
- **Documented exception:** Intake skips its LLM call when the input is unprocessable (`processability == NONE`). The case escalates without spending money on unusable input.

**Refusals (R8)**

- When Claude returns `stop_reason="refusal"`, the case escalates to REFER with reason `MODEL_REFUSAL` and is not retried.
- We deliberately do **not** fall back to another model, even though the SDK documents a client-side fallback for Opus 5. Otherwise the decision-maker could change silently on a case, and the audit record would no longer reflect one consistent policy.
- *Amended by [ADR-0005](0005-model-selection-and-fallback.md) (2026-12-01):* retryable failures such as timeouts and rate limits now fall back to the other model on the last attempt, and that attempt is recorded. Refusals are unchanged and still escalate.

## Consequences

**Good**

- The score, gates and evidence checks can be tested exhaustively, and they give the same answer every time.
- The LLM cannot invent evidence, change the score, or force an APPROVE or DENY.
- Every LLM claim that was overridden, downgraded or rejected is visible in the case.

**Costs and limits**

- Each agent has extra post-LLM code to write and test.
- Some LLM insight is shown only as "unverified" when it cannot be tied to evidence.
- A refusal always ends in human review, even where another model might have answered.
