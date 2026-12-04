"""The outcome report: expected versus actual results per scenario (Phase 7).

It is built for comparing prompt changes: the same scenarios are run a few times
before and after a change, and this report shows what moved.
"""

from pathlib import Path

from pydantic import JsonValue

from src.evidence.dataset import load_scenario
from src.schemas.case import CaseRecord, SystemDecision
from src.schemas.common import AgentName
from src.schemas.outcome_report import OutcomeTotals, ScenarioOutcomeRow


def scenario_outcome_rows(
    cases: list[CaseRecord], synthetic_data_dir: Path
) -> list[ScenarioOutcomeRow]:
    """Return one row per scenario among the decided cases, by scenario ID.

    A case from a JSON file has no scenario, and so no expected result; it is
    left out.

    Args:
        cases: decided cases, oldest first.
        synthetic_data_dir: the data folder with the scenario catalogue.
    """
    by_scenario: dict[str, list[CaseRecord]] = {}
    for case in cases:
        if case.scenario_id is None or case.final_state is None:
            continue
        if case.scenario_id not in by_scenario:
            by_scenario[case.scenario_id] = []
        by_scenario[case.scenario_id].append(case)
    rows = []
    for scenario_id in sorted(by_scenario):
        rows.append(
            scenario_outcome_row(
                scenario_id, by_scenario[scenario_id], synthetic_data_dir
            )
        )
    return rows


def scenario_outcome_row(
    scenario_id: str, cases: list[CaseRecord], synthetic_data_dir: Path
) -> ScenarioOutcomeRow:
    """Sum up one scenario's decided cases against its expected result."""
    expected = load_scenario(synthetic_data_dir, scenario_id).expected
    outcomes = []
    matched = 0
    review_flags = 0
    rejected_items = 0
    for case in cases:
        if case.final_state is None:
            continue
        decision = SystemDecision.model_validate(case.final_state["system_decision"])
        outcomes.append(decision.outcome)
        same_outcome = decision.outcome == expected.outcome
        if same_outcome and decision.reason_codes == expected.reason_codes:
            matched = matched + 1
        review_flags = review_flags + review_flag_count(case.final_state)
        rejected_items = rejected_items + rejected_item_count(case.final_state)
    return ScenarioOutcomeRow(
        scenario_id=scenario_id,
        expected_outcome=expected.outcome,
        runs=len(outcomes),
        outcomes=outcomes,
        matched=matched,
        review_flags=review_flags,
        rejected_items=rejected_items,
    )


def review_flag_count(final_state: dict[str, JsonValue]) -> int:
    """Count the considerations Risk scoring marked for human review."""
    risk = final_state[AgentName.RISK_SCORING]
    # An escalated case never reached Risk scoring, so its slot is empty.
    if not isinstance(risk, dict) or risk == {}:
        return 0
    considerations = risk["considerations"]
    if not isinstance(considerations, list):
        return 0
    count = 0
    for consideration in considerations:
        if isinstance(consideration, dict) and consideration["warrants_human_review"]:
            count = count + 1
    return count


def rejected_item_count(final_state: dict[str, JsonValue]) -> int:
    """Count the model items every agent rejected."""
    count = 0
    for agent in AgentName:
        slot = final_state[agent]
        # An agent that never ran has an empty slot.
        if not isinstance(slot, dict) or slot == {}:
            continue
        rejected = slot["rejected_llm_items"]
        if isinstance(rejected, list):
            count = count + len(rejected)
    return count


def outcome_totals(rows: list[ScenarioOutcomeRow]) -> OutcomeTotals:
    """Add up every scenario's runs, matches, review flags and rejected items."""
    matched = 0
    runs = 0
    review_flags = 0
    rejected_items = 0
    for row in rows:
        matched = matched + row.matched
        runs = runs + len(row.outcomes)
        review_flags = review_flags + row.review_flags
        rejected_items = rejected_items + row.rejected_items
    return OutcomeTotals(
        matched=matched,
        runs=runs,
        review_flags=review_flags,
        rejected_items=rejected_items,
    )
