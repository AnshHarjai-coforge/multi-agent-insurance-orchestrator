# Failure handling demo: retry, then escalate (lab Part 5)

Live run on 2026-12-04 against Microsoft Foundry, with LangSmith on. Both cases run
APP-1007 with a fault plan from `data/synthetic/scenarios.json`: the fault injector
(`src/llm/faults.py`) makes Risk scoring's first LLM calls time out before they
reach the model, so a simulated timeout costs nothing. Retries come from LangGraph's
`RetryPolicy` (`src/orchestration/failure.py`); attempts 1 and 2 use the agent's
model (Sonnet 5) and attempt 3 uses the other one (Opus 5, ADR-0005). The HTTP log
lines are left out because they name the Azure resource.

## SCN-07: a temporary failure recovers

Risk scoring times out twice; attempt 3 runs on Opus 5, succeeds, and the case ends
with its normal decision.

```
$ uv run python scripts/run_case.py --scenario SCN-07 --llm foundry
2026-12-04 12:56:08,036 INFO src.observability.recorder case C-20261204-2B145424 event 1 case.submitted agent=None attempt=None
2026-12-04 12:56:08,073 INFO src.observability.recorder case C-20261204-2B145424 event 2 agent.attempt_started agent=intake attempt=1
2026-12-04 12:56:10,196 INFO src.observability.recorder case C-20261204-2B145424 event 3 agent.attempt_succeeded agent=intake attempt=1
2026-12-04 12:56:10,200 INFO src.observability.recorder case C-20261204-2B145424 event 4 agent.attempt_started agent=enrichment attempt=1
2026-12-04 12:56:17,716 INFO src.observability.recorder case C-20261204-2B145424 event 5 agent.attempt_succeeded agent=enrichment attempt=1
2026-12-04 12:56:17,719 INFO src.observability.recorder case C-20261204-2B145424 event 6 agent.attempt_started agent=risk_scoring attempt=1
2026-12-04 12:56:17,724 INFO src.observability.recorder case C-20261204-2B145424 event 7 agent.attempt_failed agent=risk_scoring attempt=1
2026-12-04 12:56:19,214 INFO src.observability.recorder case C-20261204-2B145424 event 8 agent.attempt_started agent=risk_scoring attempt=2
2026-12-04 12:56:19,219 INFO src.observability.recorder case C-20261204-2B145424 event 9 agent.attempt_failed agent=risk_scoring attempt=2
2026-12-04 12:56:21,242 INFO src.observability.recorder case C-20261204-2B145424 event 10 agent.attempt_started agent=risk_scoring attempt=3
2026-12-04 12:56:38,163 INFO src.observability.recorder case C-20261204-2B145424 event 11 agent.attempt_succeeded agent=risk_scoring attempt=3
2026-12-04 12:56:38,166 INFO src.observability.recorder case C-20261204-2B145424 event 12 agent.attempt_started agent=recommendation attempt=1
2026-12-04 12:56:49,118 INFO src.observability.recorder case C-20261204-2B145424 event 13 agent.attempt_succeeded agent=recommendation attempt=1
2026-12-04 12:56:49,121 INFO src.observability.recorder case C-20261204-2B145424 event 14 case.decided agent=None attempt=None
fault plan: the first 2 risk_scoring calls time out
case C-20261204-2B145424 (SCN-07, llm=foundry)
intake: FULL facts=13 issues=0
enrichment: lookups=4 conflicts=0 data_gaps=0 findings=5
risk_scoring: score=15 band=APPROVE factors=4 knockouts=0 considerations=3
recommendation: APPROVE (model proposed APPROVE) allowed=APPROVE/REFER citations=7 VERIFIED
risk_scoring attempt 1/3: failed (timeout) on claude-sonnet-5
risk_scoring attempt 2/3: failed (timeout) on claude-sonnet-5
risk_scoring attempt 3/3: succeeded on claude-opus-5
decision: APPROVE (APPROVE_BAND) policy 2026.12-illustrative
trace: uv run python scripts/show_trace.py C-20261204-2B145424
exit 0
```

```
$ uv run python scripts/show_trace.py C-20261204-2B145424
case C-20261204-2B145424: application APP-1007, scenario SCN-07, llm=foundry, DECIDED at 2026-12-04 17:56:49 UTC
LangSmith root run: d1e22938-82a4-4a04-bfb3-8a3dc79aa9f6
┏━━━━━━━━━━━━━━━━┳━━━━━━━━━┳━━━━━━━━━━━┳━━━━━━━━━━━━━━━┳━━━━━━━━━┳━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━┓
┃ agent          ┃ attempt ┃ status    ┃ started (UTC) ┃ seconds ┃ deployment      ┃ in tokens ┃ out tokens ┃ cost $ ┃ error   ┃
┡━━━━━━━━━━━━━━━━╇━━━━━━━━━╇━━━━━━━━━━━╇━━━━━━━━━━━━━━━╇━━━━━━━━━╇━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━┩
│ intake         │ 1       │ succeeded │ 17:56:08.073  │ 2.1     │ claude-sonnet-5 │ 2598      │ 130        │ 0.0065 │ -       │
│ enrichment     │ 1       │ succeeded │ 17:56:10.198  │ 7.5     │ claude-sonnet-5 │ 4308      │ 847        │ 0.0171 │ -       │
│ risk_scoring   │ 1       │ failed    │ 17:56:17.718  │ 0.0     │ claude-sonnet-5 │ -         │ -          │ -      │ timeout │
│ risk_scoring   │ 2       │ failed    │ 17:56:19.211  │ 0.0     │ claude-sonnet-5 │ -         │ -          │ -      │ timeout │
│ risk_scoring   │ 3       │ succeeded │ 17:56:21.238  │ 16.9    │ claude-opus-5   │ 5330      │ 1375       │ 0.0610 │ -       │
│ recommendation │ 1       │ succeeded │ 17:56:38.164  │ 11.0    │ claude-opus-5   │ 5256      │ 926        │ 0.0494 │ -       │
└────────────────┴─────────┴───────────┴───────────────┴─────────┴─────────────────┴───────────┴────────────┴────────┴─────────┘
decision: APPROVE (APPROVE_BAND), policy 2026.12-illustrative
```

## SCN-08: a persistent failure escalates

Risk scoring times out on all 3 attempts. The error handler writes the escalation
(failed agent, error type, attempts), Recommendation is skipped, and the case ends
REFER with `PIPELINE_FAILURE`. No exception escapes and the script exits with 0.
Intake's and Enrichment's results stay in the case.

```
$ uv run python scripts/run_case.py --scenario SCN-08 --llm foundry
2026-12-04 12:56:59,207 INFO src.observability.recorder case C-20261204-CDB33B11 event 1 case.submitted agent=None attempt=None
2026-12-04 12:56:59,245 INFO src.observability.recorder case C-20261204-CDB33B11 event 2 agent.attempt_started agent=intake attempt=1
2026-12-04 12:57:01,204 INFO src.observability.recorder case C-20261204-CDB33B11 event 3 agent.attempt_succeeded agent=intake attempt=1
2026-12-04 12:57:01,209 INFO src.observability.recorder case C-20261204-CDB33B11 event 4 agent.attempt_started agent=enrichment attempt=1
2026-12-04 12:57:09,106 INFO src.observability.recorder case C-20261204-CDB33B11 event 5 agent.attempt_succeeded agent=enrichment attempt=1
2026-12-04 12:57:09,110 INFO src.observability.recorder case C-20261204-CDB33B11 event 6 agent.attempt_started agent=risk_scoring attempt=1
2026-12-04 12:57:09,115 INFO src.observability.recorder case C-20261204-CDB33B11 event 7 agent.attempt_failed agent=risk_scoring attempt=1
2026-12-04 12:57:10,782 INFO src.observability.recorder case C-20261204-CDB33B11 event 8 agent.attempt_started agent=risk_scoring attempt=2
2026-12-04 12:57:10,786 INFO src.observability.recorder case C-20261204-CDB33B11 event 9 agent.attempt_failed agent=risk_scoring attempt=2
2026-12-04 12:57:13,117 INFO src.observability.recorder case C-20261204-CDB33B11 event 10 agent.attempt_started agent=risk_scoring attempt=3
2026-12-04 12:57:13,122 INFO src.observability.recorder case C-20261204-CDB33B11 event 11 agent.attempt_failed agent=risk_scoring attempt=3
2026-12-04 12:57:13,127 INFO src.observability.recorder case C-20261204-CDB33B11 event 12 agent.skipped agent=recommendation attempt=None
2026-12-04 12:57:13,128 INFO src.observability.recorder case C-20261204-CDB33B11 event 13 case.escalated agent=None attempt=None
2026-12-04 12:57:13,130 INFO src.observability.recorder case C-20261204-CDB33B11 event 14 case.decided agent=None attempt=None
fault plan: the first 3 risk_scoring calls time out
case C-20261204-CDB33B11 (SCN-08, llm=foundry)
intake: FULL facts=13 issues=0
enrichment: lookups=4 conflicts=0 data_gaps=0 findings=6
risk_scoring: no result
recommendation: no result
risk_scoring attempt 1/3: failed (timeout) on claude-sonnet-5
risk_scoring attempt 2/3: failed (timeout) on claude-sonnet-5
risk_scoring attempt 3/3: failed (timeout) on claude-opus-5
escalated: PIPELINE_FAILURE (risk_scoring failed: timeout, 3 attempts)
decision: REFER (PIPELINE_FAILURE) policy 2026.12-illustrative
trace: uv run python scripts/show_trace.py C-20261204-CDB33B11
exit 0
```

```
$ uv run python scripts/show_trace.py C-20261204-CDB33B11
case C-20261204-CDB33B11: application APP-1007, scenario SCN-08, llm=foundry, DECIDED at 2026-12-04 17:57:13 UTC
LangSmith root run: c48ec84a-f7f8-49bb-9d19-68c7db01b2a6
┏━━━━━━━━━━━━━━━━┳━━━━━━━━━┳━━━━━━━━━━━┳━━━━━━━━━━━━━━━┳━━━━━━━━━┳━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━┓
┃ agent          ┃ attempt ┃ status    ┃ started (UTC) ┃ seconds ┃ deployment      ┃ in tokens ┃ out tokens ┃ cost $ ┃ error   ┃
┡━━━━━━━━━━━━━━━━╇━━━━━━━━━╇━━━━━━━━━━━╇━━━━━━━━━━━━━━━╇━━━━━━━━━╇━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━┩
│ intake         │ 1       │ succeeded │ 17:56:59.245  │ 2.0     │ claude-sonnet-5 │ 2598      │ 127        │ 0.0065 │ -       │
│ enrichment     │ 1       │ succeeded │ 17:57:01.207  │ 7.9     │ claude-sonnet-5 │ 4308      │ 989        │ 0.0185 │ -       │
│ risk_scoring   │ 1       │ failed    │ 17:57:09.108  │ 0.0     │ claude-sonnet-5 │ -         │ -          │ -      │ timeout │
│ risk_scoring   │ 2       │ failed    │ 17:57:10.779  │ 0.0     │ claude-sonnet-5 │ -         │ -          │ -      │ timeout │
│ risk_scoring   │ 3       │ failed    │ 17:57:13.113  │ 0.0     │ claude-opus-5   │ -         │ -          │ -      │ timeout │
│ recommendation │ -       │ skipped   │ 17:57:13.125  │ -       │ -               │ -         │ -          │ -      │ -       │
└────────────────┴─────────┴───────────┴───────────────┴─────────┴─────────────────┴───────────┴────────────┴────────┴─────────┘
decision: REFER (PIPELINE_FAILURE), policy 2026.12-illustrative
```

## Cost of the two cases

```
$ uv run python scripts/cost_report.py --latest 2 --markdown
```

| case | scenario | outcome | wall s | agents s | LLM s | Python ms | calls | in tokens | out tokens | cost $ | retries | retry s | retry $ | unknown tokens |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| C-20261204-2B145424 | SCN-07 | APPROVE | 41.1 | 37.5 | 37.5 | 38 | 4 | 17492 | 3278 | 0.1340 | 2 | 3.5 | 0.0000 | 2 |
| C-20261204-CDB33B11 | SCN-08 | REFER | 13.9 | 9.9 | 9.8 | 29 | 2 | 6906 | 1116 | 0.0250 | 2 | 4.0 | 0.0000 | 3 |

5 failed attempts have unknown tokens (timeouts); their cost is unknown and not included. Simulated timeouts cost nothing.

5 failed attempts have unknown tokens (timeouts); their cost is unknown and not
included. Simulated timeouts cost nothing. The two cases cost $0.159 together.

The LangSmith root run of each case is printed under its trace above; open it in
the project named by `LANGSMITH_PROJECT` to see the same attempts there.
