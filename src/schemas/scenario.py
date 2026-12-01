"""The scenario catalogue: each test case, its fault plan and its expected result."""

from datetime import date
from enum import StrEnum

from pydantic import BaseModel

from src.schemas.common import AgentName
from src.schemas.intake import Processability
from src.schemas.recommendation import GateId, Outcome, ReasonCode
from src.schemas.risk import RiskBand


class FaultKind(StrEnum):
    """The failures a fault plan can simulate."""

    TIMEOUT = "TIMEOUT"
    RATE_LIMIT = "RATE_LIMIT"
    UNAVAILABLE = "UNAVAILABLE"
    OUTPUT_INVALID = "OUTPUT_INVALID"
    REFUSAL = "REFUSAL"
    CONFIGURATION = "CONFIGURATION"
    SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"


class FaultPlan(BaseModel):
    """A deliberate failure for a demo or test. It never lives in applicant data."""

    agent: AgentName
    error_kind: FaultKind
    # How many calls fail before calls succeed again; None means every call fails.
    fail_times: int | None
    delay_seconds: float


class ExpectedFactor(BaseModel):
    """One scoring rule we expect to apply, with its hand-computed points."""

    rule_id: str
    points: int


class ScenarioExpectation(BaseModel):
    """The hand-worked result for a scenario. Later phases test against it."""

    outcome: Outcome
    processability: Processability
    # None when the case never reaches scoring.
    score: int | None
    band: RiskBand | None
    factors: list[ExpectedFactor]
    knockouts: list[str]
    referrals: list[str]
    missing_inputs: list[str]
    gates: list[GateId]
    reason_codes: list[ReasonCode]


class Scenario(BaseModel):
    """One test case: which application to run, how, and what should happen."""

    scenario_id: str
    title: str
    # A file name inside data/synthetic/applications/.
    application_file: str
    demonstrates: str
    fault_plan: FaultPlan | None
    expected: ScenarioExpectation
    # Plain-language notes: how the score was worked out, and what to show in a demo.
    notes: list[str]


class ScenarioCatalogue(BaseModel):
    """The whole scenarios.json file."""

    dataset_version: str
    # Every application is submitted on this date, so ages and windows are fixed.
    reference_date: date
    scenarios: list[Scenario]
