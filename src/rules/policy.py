"""The underwriting policy: its shape, and loading it from the TOML file.

The classes are Pydantic models, so a mistake in the policy file (a missing section,
a word where a number belongs) is caught when the file is loaded, not halfway
through scoring a case.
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
    """The policy's version and disclaimer, recorded on every decision."""

    policy_version: str
    disclaimer: str


class ScoreLimits(BaseModel):
    """The starting score and the range the score is kept inside."""

    base: int
    min: int
    max: int


class Bands(BaseModel):
    """Where the approve, refer and deny bands start and end."""

    approve_max: int
    deny_min: int
    borderline_margin: int


class Lookback(BaseModel):
    """How many months back each kind of event counts."""

    minor_violation_months: int
    major_violation_months: int
    at_fault_accident_months: int
    other_claim_months: int
    dui_months: int
    disclosure_months: int


class ViolationCodes(BaseModel):
    """Which AAMVA ACD codes are major violations and which are DUIs."""

    major: list[str]
    dui: list[str]


class ClaimRules(BaseModel):
    """Which claims count, and which count as at-fault accidents."""

    at_fault_codes: list[str]
    min_paid_usd: int


class PriorInsuranceRules(BaseModel):
    """How long a gap in cover may be before it counts as no prior insurance."""

    max_lapse_days: int


class ScoringRule(BaseModel):
    """One scoring rule: if the fact matches, add the points."""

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
    """A knockout or refer rule: if the fact matches, the rule applies."""

    id: str
    label: str
    fact: str
    operator: Operator
    value: bool | int | float | str | list[int]


class IntakeRules(BaseModel):
    """Which fields Intake requires, and the limits it checks values against."""

    critical_fields: list[str]
    optional_fields: list[str]
    min_driver_age: int
    max_driver_age: int
    max_annual_mileage: int
    suspicious_phrases: list[str]


class SourceRules(BaseModel):
    """Which outside sources must return a record for a decision to be made."""

    required: list[SourceType]


class GateRules(BaseModel):
    """Switches and lists used by the decision gates."""

    allow_automated_deny: bool
    out_of_appetite_facts: list[str]


class UnderwritingPolicy(BaseModel):
    """The whole policy file."""

    meta: PolicyMeta
    score: ScoreLimits
    bands: Bands
    lookback: Lookback
    violation_codes: ViolationCodes
    claims: ClaimRules
    prior_insurance: PriorInsuranceRules
    rules: list[ScoringRule]
    knockouts: list[EligibilityRule]
    refer_rules: list[EligibilityRule]
    intake: IntakeRules
    sources: SourceRules
    conflicts: dict[ConflictType, ConflictSeverity]
    gates: GateRules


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


def operator_value_problems(
    rule_id: str, operator: Operator, value: bool | int | float | str | list[int]
) -> list[str]:
    """Report a value that does not suit its operator."""
    if operator == Operator.BETWEEN:
        if isinstance(value, list) and len(value) == 2:
            return []
        return [f"rule {rule_id}: 'between' needs a value like [low, high]"]
    if isinstance(value, list):
        return [f"rule {rule_id}: only 'between' takes a list value"]
    return []


def rule_value_problems(policy: UnderwritingPolicy) -> list[str]:
    """Check every rule's value against its operator."""
    problems: list[str] = []
    for rule in policy.rules:
        problems = problems + operator_value_problems(
            rule.id, rule.operator, rule.value
        )
    for eligibility_rule in policy.knockouts + policy.refer_rules:
        problems = problems + operator_value_problems(
            eligibility_rule.id, eligibility_rule.operator, eligibility_rule.value
        )
    return problems


def missing_conflict_severity_problems(policy: UnderwritingPolicy) -> list[str]:
    """Report conflict types that have no severity in the policy."""
    problems = []
    for conflict_type in ConflictType:
        if conflict_type not in policy.conflicts:
            problems.append(f"conflict type {conflict_type} has no severity")
    return problems


def find_policy_problems(policy: UnderwritingPolicy) -> list[str]:
    """Run every consistency check on a policy and return all problems found."""
    return (
        duplicate_rule_id_problems(policy)
        + band_problems(policy)
        + rule_value_problems(policy)
        + missing_conflict_severity_problems(policy)
    )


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
    problems = find_policy_problems(policy)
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
