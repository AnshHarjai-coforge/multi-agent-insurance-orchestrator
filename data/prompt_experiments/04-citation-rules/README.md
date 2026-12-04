# Round 4: change d, citation rules

## What changed (`changes.diff`, commit `ed7f8a5`)

Every model citation is checked by the evidence validator, and a bad one is rejected and recorded (it never reaches a decision). Rounds 1 to 3 rejected 4, 3 and 5 items, always for the same few mistakes:
- a rule ID such as `R-005` used as a record ID
- the statement cited as `applicant_statement`, `/applicant_statement` or the word `application` instead of the application ID
- a quote on a number field
- a conflict ID (`CF-01`) listed as a key factor

- **Enrichment and Risk scoring prompts** gained four rules for every pointer:
  - `source_id` is a record ID or the application ID, never the ID of a rule, fact, factor, finding, consideration or conflict.
  - The statement is cited with the application ID and `/applicant_statement`.
  - `field_path` always starts with `/`.
  - A `quote` is only for free text, never for a number, a date or a code.
- **Recommendation prompt:** a conflict, gate, rule or fact is not a key factor; name it in the rationale instead.

## Result (same 18 runs as rounds 1 to 3)

**Matched 18 of 18 runs** (round 3: 18 of 18). **1 rejected item** (5). 5 review flags (10). Cost $1.92 ($0.107 per case); p95 60.5 s (44.9 s).

- The one rejected item is a rule ID (`R-004`) used as a source, in one SCN-10 run. The rule is in the prompt now, but the model still slipped once in 18 runs, and the validator caught it.
- The outcomes held: SCN-01 and SCN-07 approve, SCN-02 and SCN-10 deny, SCN-04 and SCN-13 refer, every run.
- **The cost of the rules: latency rose** against round 3 (p95 60.5 s against 44.9 s; mean 40.3 s against 34.1 s), and cost per case rose from $0.099 to $0.107.
  - Most of the rise is Risk scoring: its output tokens rose by about 31% (26,585 against 20,301 over the 18 runs) and its mean time from 10.7 s to 15.0 s (p95 21.1 s to 34.6 s). Output tokens include the model's thinking, so it most likely spends longer checking its citations against the new rules.
  - Input tokens grew by only about 3%.
  - Eighteen runs cannot fully separate this from run-to-run variation; rounds 1 and 2 had means of 37.2 s and 40.5 s with the older prompts.

## Files

As in round 3: `batch.txt`, `outcomes.txt`, `outcomes.md`, `cost.md`, `details.txt` and `changes.diff`.
