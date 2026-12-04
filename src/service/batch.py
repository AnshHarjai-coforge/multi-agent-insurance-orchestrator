"""Run many scenarios through the pipeline, a few at a time (PRD E.4, M.4).

The batch measures cost and latency over many live cases, and throughput for the
overnight-batch question. Each case is an ordinary submit_case call, so the
spending cap is checked before every live case.
"""

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from src.config import Settings
from src.service.build import Components


def batch_scenario_ids(synthetic_data_dir: Path, choice: str, repeat: int) -> list[str]:
    """Return the scenario IDs to run, in order, from "all" or "SCN-01,SCN-04"."""
    raise NotImplementedError


def run_batch(
    scenario_ids: list[str],
    components: Components,
    settings: Settings,
    clock: Callable[[], datetime],
    concurrency: int,
) -> list[str]:
    """Run each scenario as a case; return one line per case, in the same order."""
    raise NotImplementedError
