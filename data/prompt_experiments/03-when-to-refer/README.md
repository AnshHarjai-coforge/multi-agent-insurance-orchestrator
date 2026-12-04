# Round 3: changes a and b, say when REFER is warranted and when a point needs human review

## What changed (`changes.diff`, commit `709d0a1`)

In rounds 1 and 2 the recommender referred SCN-02 and SCN-10 instead of denying them, although the gates allowed DENY. The prompts caused it. Risk scoring was told to mark a point for human review "if a human should look at it", and the recommender was told it "may always choose REFER … for example [for] a consideration marked for human review". Every flag therefore became a referral, even when the flagged point only made the case worse.

- **(a) Recommendation prompt:** when APPROVE or DENY is allowed, choose REFER only if an open point, once a human settles it, could change the outcome.
  - A point that only adds to the reasons for the outcome (a doubt about honesty, an unassessed driver on a case already denied) is not a reason to refer.
  - Writing the cover differently is a new application.
  - A review flag is a reason to apply this test, not a reason to refer by itself.
- **(b) Risk scoring prompt:** set `warrants_human_review` only when a human's answer could change the outcome the score and rules point to (move the band, remove or add a knockout). Do not repeat what a knockout or refer rule already covers.

The gates did not change: the model still chooses only among the outcomes the rules allow, and REFER is still always available when a point could reverse the decision.

## Result (same 18 runs as rounds 1 and 2)

**Matched 18 of 18 runs** (round 2: 15 of 18). **10 review flags** (21), 5 rejected items (3). Cost $1.79 ($0.099 per case); p95 44.9 s (60.1 s).

- **SCN-02: 3 of 3 DENY** (round 2: 2 of 3) and **0 review flags** (3).
- **SCN-10: 3 of 3 DENY** (round 2: 1 of 3).
- SCN-01 and SCN-07 still approve 3 of 3, and SCN-04 and SCN-13 still refer 3 of 3 (their gates allow only REFER).
- **Rejected items:** three citations of the statement with a wrong source (`applicant_statement` or `/applicant_statement` instead of the application ID), and two key factors naming a conflict (`CF-01`), which is not a factor. Round 4 addresses these.

## Files

As in round 2: `batch.txt`, `outcomes.txt`, `outcomes.md`, `cost.md`, `details.txt` and `changes.diff`.
