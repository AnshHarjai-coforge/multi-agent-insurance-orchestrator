# Round 5: all 13 scenarios on the final prompts

## What ran

Every scenario once with the prompts after changes a to d (commit `ed7f8a5`). This checks the seven scenarios the experiment set did not include, and records fresh offline answers for `--llm fake`.

## Result

**Matched 12 of 13 runs.** 7 review flags, **0 rejected items**. Cost $1.20 ($0.092 per case); mean 32.4 s, p95 46.5 s; 207 cases per hour at 2 at a time.

- **The one "miss" is SCN-08, and it is the right answer.** SCN-08 is SCN-07's application plus a fault plan that makes every Risk scoring attempt time out, so it escalates. Fault plans and retries arrive in Phase 8. Without them it is a clean case and should be approved, like SCN-07.
  - In the first Phase 7 batch, before these changes, it was referred over the 2022 speeding ticket.
  - Now the recommender says the ticket is "already outside the 36-month lookback" and approves.
- Every other scenario reached its expected outcome and reason codes. That includes the ones the experiment set left out: SCN-03 (missing data), SCN-05 (a missing record), SCN-06 (borderline score), SCN-09 (unprocessable), SCN-11 (rideshare use) and SCN-12 (a prompt injection in the statement).

## Offline answers

`offline_answers.txt` is the output of `save_offline_answers.py --latest 31`, which covers this batch and round 4 (the same prompts).
- 12 of the 13 files were re-recorded; SCN-09's stays `{}` (no model call).
- SCN-08's file is a copy of SCN-07's, because both run the same application (a Phase 4 decision).
- The whole test suite passes on them.

## Files

`batch.txt`, `outcomes.txt`, `outcomes.md`, `cost.md`, `details.txt` and `offline_answers.txt`.
