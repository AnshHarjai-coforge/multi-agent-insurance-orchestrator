"""The rows of the outcome report: what each scenario was expected to do, and did.

It shows, for prompt changes, how often live runs reach the catalogue's expected
result, how often Risk scoring asked for human review, and how many model items
the checks rejected.
"""

from pydantic import BaseModel

from src.schemas.recommendation import Outcome


class ScenarioOutcomeRow(BaseModel):
    """One scenario over all its runs."""

    scenario_id: str
    expected_outcome: Outcome
    # Each run's outcome, oldest first; its length is the number of runs.
    outcomes: list[Outcome]
    # Runs whose outcome and reason codes both equal the expected ones.
    matched: int
    # Considerations marked for human review, over all runs.
    review_flags: int
    # Model items any agent rejected, over all runs.
    rejected_items: int


class OutcomeTotals(BaseModel):
    """Every scenario's row added up, for the report's last line."""

    matched: int
    runs: int
    review_flags: int
    rejected_items: int
