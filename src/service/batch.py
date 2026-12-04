"""Run many scenarios through the pipeline, a few at a time (PRD E.4, M.4).

The batch measures cost and latency over many live cases, and throughput for the
overnight-batch question. Each case is an ordinary submit_case call, so the
spending cap is checked before every live case.
"""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from src.config import Settings
from src.evidence.dataset import load_catalogue, load_scenario_application
from src.schemas.batch import BatchCaseResult
from src.schemas.case import SystemDecision
from src.service.build import Components, build_llm, choose_fault_plan
from src.service.case_service import SpendingCapError, submit_case


def batch_scenario_ids(synthetic_data_dir: Path, choice: str, repeat: int) -> list[str]:
    """Return the scenario IDs to run, in order, from "all" or "SCN-01,SCN-04".

    With repeat 2 the whole list runs twice (A, B, A, B), so repeats of one
    scenario are spread over the batch instead of running back to back.

    Raises:
        ValueError: a scenario is not in the catalogue, or repeat is below 1.
    """
    if repeat < 1:
        raise ValueError("repeat must be 1 or more")
    known = []
    for scenario in load_catalogue(synthetic_data_dir).scenarios:
        known.append(scenario.scenario_id)
    if choice == "all":
        chosen = known
    else:
        chosen = choice.split(",")
    for scenario_id in chosen:
        if scenario_id not in known:
            raise ValueError(f"unknown scenario {scenario_id}")
    ids = []
    for _ in range(repeat):
        ids.extend(chosen)
    return ids


def run_batch(
    scenario_ids: list[str],
    components: Components,
    settings: Settings,
    clock: Callable[[], datetime],
    concurrency: int,
    fault_flag: str | None,
) -> list[BatchCaseResult]:
    """Run each scenario as a case; return one result per case, in the same order.

    `concurrency` cases run at once, each on its own thread; a low number keeps
    a live batch inside the Foundry rate limits (R5). A case that stops does not
    stop the others: its line says why. Each case uses its scenario's fault
    plan, unless fault_flag (the --fault text) replaces it for every case.
    """
    futures = []
    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        for scenario_id in scenario_ids:
            futures.append(
                executor.submit(
                    run_batch_case,
                    scenario_id,
                    components,
                    settings,
                    clock,
                    fault_flag,
                )
            )
    # Read in the order submitted, whichever case finished first.
    results = []
    for future in futures:
        results.append(future.result())
    return results


def run_batch_case(
    scenario_id: str,
    components: Components,
    settings: Settings,
    clock: Callable[[], datetime],
    fault_flag: str | None,
) -> BatchCaseResult:
    """Run one scenario as a case and describe how it ended in one line.

    An agent that fails for good escalates the case, which then ends REFER like
    any other. Any error outside the agents ends only this case: the line says
    it stopped and why.
    """
    try:
        application = load_scenario_application(
            settings.synthetic_data_dir, scenario_id
        )
        fault_plan = choose_fault_plan(
            settings.synthetic_data_dir, scenario_id, fault_flag
        )
        llm = build_llm(settings, scenario_id, fault_plan)
        record = submit_case(application, scenario_id, llm, components, settings, clock)
    except (SpendingCapError, ValueError, OSError) as error:
        return BatchCaseResult(line=f"{scenario_id} stopped: {error}", decided=False)
    except Exception as error:
        # Anything else (a bug, a locked database) must not stop the other cases
        # or lose their lines, so it is reported here too, by its kind.
        kind = type(error).__name__
        line = f"{scenario_id} stopped (unexpected {kind}): {error}"
        return BatchCaseResult(line=line, decided=False)
    if record.final_state is None or record.decided_at is None:
        line = f"{scenario_id} {record.case_id} has no decision"
        return BatchCaseResult(line=line, decided=False)
    decision = SystemDecision.model_validate(record.final_state["system_decision"])
    seconds = (record.decided_at - record.submitted_at).total_seconds()
    line = (
        f"{scenario_id} {record.case_id} {decision.outcome} "
        f"({', '.join(decision.reason_codes)}) in {seconds:.1f} s"
    )
    return BatchCaseResult(line=line, decided=True)
