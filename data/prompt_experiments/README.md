# Prompt experiments (Phase 7)

The live cost and latency runs showed the pipeline referring cases to a human more often than the scenario catalogue expects, and the evidence check rejecting a few model citations. These rounds changed the prompts **one step at a time**. Each round re-ran the **same 18 live cases** (SCN-01, SCN-02, SCN-04, SCN-07, SCN-10 and SCN-13, three times each) to measure what moved. A final round ran all 13 scenarios.

## The story in one table

| Round | Change | Runs that matched the expected result | Review flags | Rejected items | $ per case | Mean s | p95 s |
|---|---|---|---|---|---|---|---|
| [1](01-baseline/) | Baseline | 15 of 18 | 21 | 4 | 0.105 | 37.2 | 52.2 |
| [2](02-dates-and-windows/) | (c) give Risk scoring the submission date and lookback windows | 15 of 18 | 21 | 3 | 0.109 | 40.5 | 60.1 |
| [3](03-when-to-refer/) | (a, b) say when REFER is warranted and when a point needs human review | **18 of 18** | 10 | 5 | 0.099 | 34.1 | 44.9 |
| [4](04-citation-rules/) | (d) citation rules | 18 of 18 | 5 | **1** | 0.107 | 40.3 | 60.5 |
| [5](05-all-scenarios/) | All 13 scenarios on the final prompts | 12 of 13 (SCN-08 by design) | 7 | **0** | 0.092 | 32.4 | 46.5 |

- **Matched:** the run's outcome and reason codes equal the catalogue's expectation.
- **Review flags:** considerations Risk scoring marked for human review.
- **Rejected items:** model citations or IDs that the evidence check refused. They never reach a decision.

## Per scenario (rounds 1 to 4, three runs each)

| Scenario | Expected | Round 1 | Round 2 | Round 3 | Round 4 | What moved it |
|---|---|---|---|---|---|---|
| SCN-07 | APPROVE | 2 of 3 | **3 of 3** | 3 of 3 | 3 of 3 | (c): the model stopped flagging a 2022 ticket that is outside the 36-month window |
| SCN-10 | DENY | 1 of 3 | 1 of 3 | **3 of 3** | 3 of 3 | (a, b): a DUI knockout is no longer referred over points that only add risk |
| SCN-02 | DENY | 3 of 3 | 2 of 3 | **3 of 3** | 3 of 3 | (a, b): a candour doubt that strengthens a DENY is no longer a reason to refer; SCN-02 varied before the change (3 of 5 in the first Phase 7 batch) |
| SCN-01 | APPROVE | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 | held |
| SCN-04 | REFER | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 | held (the conflict gate allows only REFER) |
| SCN-13 | REFER | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 | held (the conflict gate allows only REFER) |

## What did not change

The gates and the evidence check were never touched.
- The model still chooses only among the outcomes the rules allow.
- An APPROVE or DENY still needs verified citations.
- REFER is still always available when an open point could reverse the decision.

The prompt changes only moved cases between REFER and an outcome the rules already allowed.

## Trade-off seen in round 4

The citation rules cut rejected items from 5 to 1, but Risk scoring wrote about 31% more output tokens (its thinking), so its mean time rose from 10.7 s to 15.0 s. Round 5's all-scenario run on the same prompts was faster again (mean 32.4 s), so part of round 4's rise is run-to-run variation.

## Each round's folder

- `README.md`: what changed and why, and the result.
- `changes.diff`: the exact prompt change (rounds 2 to 4).
- `outcomes.txt`: the terminal table from `scripts/outcome_report.py` (good for screenshots). `outcomes.md` is the same table in Markdown.
- `cost.md`: cost and latency per case, per agent and in total, from `scripts/cost_report.py`.
- `details.txt`: the recommender's rationale for every missed run, the considerations it acted on, and every rejected item, read from the case store.
- `batch.txt`: each case's outcome and time as `scripts/run_batch.py` printed it.

Together the five rounds cost $8.76 of live calls.
