"""The underwriting policy: its shape, and loading it from the TOML file.

There is one class per section of the policy file, so a mistake in the file (a
missing section, a word where a number belongs) is caught when the file is
loaded, not halfway through scoring a case.
"""

import tomllib
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ValidationError

from src.schemas.enrichment import ConflictSeverity, ConflictType
from src.schemas.sources import SourceType


class PolicyError(Exception):
    """The policy file loaded, but its contents do not make sense together."""


class Operator(StrEnum):
    """How a rule compares a fact with its value."""

    LT = "lt"
    LTE = "lte"
    GT = "gt"
    GTE = "gte"
    EQ = "eq"
    # The value is [low, high], and both ends are included.
    BETWEEN = "between"


class PolicyMeta(BaseModel):
    """[meta]: the policy's version and disclaimer, recorded on every decision."""

    policy_version: str
    disclaimer: str


class ScoreLimits(BaseModel):
    """[score]: the starting score and the range the score is kept inside."""

    base: int
    min: int
    max: int


class Bands(BaseModel):
    """[bands]: where the approve, refer and deny bands start and end."""

    approve_max: int
    deny_min: int
    borderline_margin: int


class HistoryRules(BaseModel):
    """[history]: how the driving and insurance history is counted."""

    minor_violation_months: int
    major_violation_months: int
    at_fault_accident_months: int
    other_claim_months: int
    dui_months: int
    major_violation_codes: list[str]
    dui_codes: list[str]
    at_fault_codes: list[str]
    min_claim_paid_usd: int
    max_lapse_days: int
    disclosure_months: int


class IntakeRules(BaseModel):
    """[intake]: which fields are critical, the allowed ranges and injection phrases."""

    # JSON Pointers into the application, for example "/vehicle/vin".
    critical_fields: list[str]
    # If any of these is missing or invalid, the application is unprocessable.
    unprocessable_without: list[str]
    min_driver_age: int
    max_driver_age: int
    max_annual_mileage: int
    injection_phrases: list[str]


class SourceRules(BaseModel):
    """[sources]: the outside sources a decision cannot do without."""

    required: list[SourceType]


class GateRules(BaseModel):
    """[gates]: switches for the decision gates."""

    allow_automated_deny: bool
    out_of_appetite_facts: list[str]


class ScoringRule(BaseModel):
    """One [[rules]] entry: if the fact matches, add the points."""

    id: str
    label: str
    fact: str
    operator: Operator
    # A list only for the "between" operator.
    value: bool | int | float | str | list[int]
    points: int
    per_count: bool = False
    # A cap for per_count rules; None means no cap.
    max_points: int | None = None


class EligibilityRule(BaseModel):
    """One [[knockouts]] or [[refer_rules]] entry: if the fact matches, it applies."""

    id: str
    label: str
    fact: str
    operator: Operator
    value: bool | int | float | str | list[int]


class UnderwritingPolicy(BaseModel):
    """The whole policy file."""

    meta: PolicyMeta
    score: ScoreLimits
    bands: Bands
    history: HistoryRules
    intake: IntakeRules
    sources: SourceRules
    conflict_severity: dict[ConflictType, ConflictSeverity]
    gates: GateRules
    rules: list[ScoringRule]
    knockouts: list[EligibilityRule]
    refer_rules: list[EligibilityRule]


def all_rule_ids(policy: UnderwritingPolicy) -> list[str]:
    """Return the IDs of every scoring, knockout and refer rule, in file order."""
    ids = []
    for rule in policy.rules:
        ids.append(rule.id)
    for eligibility_rule in policy.knockouts + policy.refer_rules:
        ids.append(eligibility_rule.id)
    return ids


def duplicate_rule_id_problems(policy: UnderwritingPolicy) -> list[str]:
    """Report every rule ID used more than once."""
    problems = []
    seen = []
    for rule_id in all_rule_ids(policy):
        if rule_id in seen:
            problems.append(f"rule ID {rule_id} is used more than once")
        seen.append(rule_id)
    return problems


def band_problems(policy: UnderwritingPolicy) -> list[str]:
    """Report bands that overlap or fall outside the score range."""
    score = policy.score
    bands = policy.bands
    problems = []
    if not score.min <= bands.approve_max < bands.deny_min <= score.max:
        problems.append(
            "bands must satisfy min <= approve_max < deny_min <= max, got "
            f"{score.min} / {bands.approve_max} / {bands.deny_min} / {score.max}"
        )
    if not score.min <= score.base <= score.max:
        problems.append(f"base score {score.base} is outside {score.min}-{score.max}")
    return problems


def conflict_severity_problems(policy: UnderwritingPolicy) -> list[str]:
    """Report every kind of conflict that has no severity in the policy file."""
    problems = []
    for conflict_type in ConflictType:
        if conflict_type not in policy.conflict_severity:
            problems.append(f"conflict_severity has no entry for {conflict_type}")
    return problems


def load_policy(path: Path) -> UnderwritingPolicy:
    """Read, validate and check the policy file.

    Raises:
        OSError: the file cannot be read.
        tomllib.TOMLDecodeError: the file is not valid TOML.
        pydantic.ValidationError: a section or value has the wrong shape.
        PolicyError: the values do not make sense together.
    """
    # tomllib needs the file opened in binary mode.
    with path.open("rb") as file:
        data = tomllib.load(file)
    policy = UnderwritingPolicy.model_validate(data)
    problems = (
        duplicate_rule_id_problems(policy)
        + band_problems(policy)
        + conflict_severity_problems(policy)
    )
    if problems:
        raise PolicyError("; ".join(problems))
    return policy


def check_policy_file(path: Path) -> list[str]:
    """Load the policy file and return its problems as text, or an empty list."""
    try:
        load_policy(path)
    except OSError as error:
        return [f"{path}: cannot read the file: {error}"]
    except tomllib.TOMLDecodeError as error:
        return [f"{path}: not valid TOML: {error}"]
    except ValidationError as error:
        return [f"{path}: {error}"]
    except PolicyError as error:
        return [f"{path}: {error}"]
    return []
