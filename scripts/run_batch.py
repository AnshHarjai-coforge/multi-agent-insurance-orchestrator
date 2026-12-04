"""Run several scenarios through the pipeline, a few at a time, and print each result.

Usage: uv run python scripts/run_batch.py --scenarios all [--llm fake|foundry]
       uv run python scripts/run_batch.py --scenarios SCN-01,SCN-02,SCN-04 --repeat 4
--repeat runs the whole list that many times. --concurrency sets how many cases run
at once (default BATCH_CONCURRENCY). --llm foundry calls Claude and costs money;
each case checks the spending cap (MAX_BUDGET_USD) before it starts. Cases running
at once all pass that check before any records its cost, so a batch can end up to
--concurrency cases over the cap.
Each scenario uses its own fault plan (SCN-07, SCN-08); --fault AGENT:TIMEOUTS
applies one plan to every case instead, and --fault none turns faults off.
Then: uv run python scripts/cost_report.py --latest <number of cases>
Exits with code 1 if any case stopped before a decision (CI's smoke run uses this).
"""

import argparse
import sys
import time
from typing import NoReturn

from src.config import load_settings
from src.llm.faults import parse_fault_flag
from src.rules.policy import PolicyError
from src.service.batch import batch_scenario_ids, run_batch
from src.service.build import build_components, start_logging, utc_now


def fail(message: str) -> NoReturn:
    """Print a message for the person running the script and stop with exit code 1."""
    print(message)
    sys.exit(1)


def parse_args(default_llm: str, default_concurrency: int) -> argparse.Namespace:
    """Read the command-line flags; the defaults come from Settings."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--scenarios", required=True, help='"all" or a list such as SCN-01,SCN-04'
    )
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--concurrency", type=int, default=default_concurrency)
    parser.add_argument("--llm", choices=["fake", "foundry"], default=default_llm)
    parser.add_argument(
        "--fault",
        help="AGENT:TIMEOUTS such as risk_scoring:2, or none; "
        "replaces every scenario's own fault plan",
    )
    return parser.parse_args()


def main() -> None:
    """Run the batch, print one line per case and the total time, and fail on a stop."""
    try:
        settings = load_settings()
    except ValueError as error:
        fail(f"settings problem: {error}")
    args = parse_args(settings.llm_mode, settings.batch_concurrency)
    if args.concurrency < 1:
        fail("--concurrency must be 1 or more")
    if args.fault is not None:
        try:
            # Checked once here, so a typo stops the batch before any case runs.
            parse_fault_flag(args.fault)
        except ValueError as error:
            fail(str(error))
    settings = settings.model_copy(update={"llm_mode": args.llm})
    start_logging(settings)
    try:
        ids = batch_scenario_ids(
            settings.synthetic_data_dir, args.scenarios, args.repeat
        )
        components = build_components(settings)
    except (ValueError, OSError, PolicyError) as error:
        fail(f"problem: {error}")
    print(f"running {len(ids)} cases, {args.concurrency} at a time, llm={args.llm}")
    started = time.monotonic()
    results = run_batch(
        ids, components, settings, utc_now, args.concurrency, args.fault
    )
    elapsed = time.monotonic() - started
    undecided = 0
    for result in results:
        print(result.line)
        if not result.decided:
            undecided = undecided + 1
    print(f"{len(ids)} cases in {elapsed:.1f} s")
    if undecided > 0:
        # A failing exit code lets the CI smoke run fail on a stopped case.
        fail(f"{undecided} of {len(ids)} cases did not reach a decision")


if __name__ == "__main__":
    main()
