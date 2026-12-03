# ADR-0006: No personal data reaches the model

- **Status:** Accepted
- **Date:** 2026-12-03
- **Source:** [PRD](../PRD.md) sections F, N and Q (Phase 4 decisions)

## Context

The agents send parts of each case to Claude on Microsoft Foundry: form answers, the applicant's statement, the outside records, and text that Python writes (conflict descriptions, data gap reasons). The owner's rule is that the models must not see any personal data.

Leaving personal fields out of the prompt is not enough, because personal values also hide in other places:

- **Record IDs:** `MVR-OH-RE447192` holds a license number, `VEH-1HGCV1F37LA012345` a VIN and `TER-43215` a ZIP. The model must see the IDs to cite them.
- **Text Python writes:** a data gap reason names the lookup key (license number, date of birth); a garaging conflict names both ZIPs.
- **The applicant's statement:** the applicant can type anything.

## Options

1. **Leave personal fields out of each prompt.** This is simple, but it misses the three places above.
2. **Stand-in labels at the LLM boundary.** Swap every personal value for a label before the call and back after it, inside Python.
3. **Add a named-entity library** (for example Microsoft Presidio with a spaCy model) to find names in free text. It runs locally, but it is a heavy dependency, and it still makes mistakes.

## Decision

**Option 2: stand-in labels, with a check that fails closed.** `src/agents/privacy.py`:

1. **Lookup table per call.** Python collects the personal values of the case from the application and the records it was given: names (word by word), date of birth, license number, VIN, street, city, ZIP codes and claim numbers. It also searches the prompt for emails, phone numbers, SSNs and VIN-like text. Each value gets a label such as `[NAME_1]`, `[LICENSE_1]` or `[ZIP_2]`.
2. **Hide.** Every occurrence in the finished user prompt is replaced, in any case, wherever it sits (record IDs and Python's own text included), but never inside a longer word or number. Longer values are replaced first.
3. **Fail closed.** If a personal value or pattern is still in the prompt, the call is not made: `NonRetryableError("privacy")`, which escalates the case like any non-retryable error. The error names only the kind of value, never the value.
4. **Restore.** The labels in the model's answer are swapped back before the post-LLM checks, so citations and quotes point at the real records and the real statement, and the evidence validator works unchanged.

**Scope (owner's choice, option (b)):** direct identifiers plus location (ZIP codes and city). Dates of tickets and claims stay: without a date of birth they identify no one, and the model needs them to judge how recent an event is. Ages and years licensed stay.

**Accepted limit:** personal details the applicant writes in their own words that no field lists and no pattern finds, such as another person's name ("my wife Maria") or an address written out, can reach the model. The dataset is synthetic and its statements hold no such details today. Option 3 stays available if this changes.

**Proof:** a test runs every agent on every scenario that reaches it and checks that the prompt it sends contains none of that case's personal values. The list of values in the test is built separately from `privacy.py`, so the test does not trust the code it checks.

## Consequences

**Good**

- The models see labels instead of names, license numbers, VINs, dates of birth, addresses, ZIPs, cities and claim numbers.
- One module does it for every agent; agents still only see `LLMClient`.
- A mistake in the hiding stops the call instead of leaking.
- Evidence and quotes stay exact, because the swap is undone before any check.

**Costs and limits**

- A name that is also an ordinary word (for example a surname "Ford" next to a Ford car) is replaced everywhere it appears. This loses a little information but never leaks.
- Free-text details that no field lists can slip through (see the accepted limit).
- The model must copy labels exactly when it quotes or cites; the prompts say so. A quote with a changed label fails its check and is rejected, which is safe.
