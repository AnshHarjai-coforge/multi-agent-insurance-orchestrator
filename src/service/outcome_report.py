"""The outcome report: expected versus actual results per scenario (Phase 7).

It is built for comparing prompt changes: the same scenarios are run a few times
before and after a change, and this report shows what moved.
"""

from pathlib import Path

from pydantic import JsonValue

from src.schemas.case import CaseRecord
from src.schemas.outcome_report import ScenarioOutcomeRow


def scenario_outcome_rows(
    cases: list[CaseRecord], synthetic_data_dir: Path
) -> list[ScenarioOutcomeRow]:
    """Return one row per scenario among the decided cases, by scenario ID."""
    raise NotImplementedError


def review_flag_count(final_state: dict[str, JsonValue]) -> int:
    """Count the considerations Risk scoring marked for human review."""
    raise NotImplementedError


def rejected_item_count(final_state: dict[str, JsonValue]) -> int:
    """Count the model items every agent rejected."""
    raise NotImplementedError
