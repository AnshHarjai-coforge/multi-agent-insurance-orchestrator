"""Score a case with the policy's rule table (PRD F.3).

Python only: the LLM may explain the score later, but nothing it says can change it.
"""

from pydantic import JsonValue

from src.rules.policy import (
    Bands,
    EligibilityRule,
    Operator,
    PolicyError,
    ScoringRule,
    UnderwritingPolicy,
)
from src.schemas.common import Fact
from src.schemas.evidence import EvidenceStatus
from src.schemas.risk import EligibilityHit, RiskAssessment, RiskBand, RiskFactor


def verified_facts_by_name(facts: list[Fact]) -> dict[str, Fact]:
    """Put the verified facts in a dict keyed by fact name.

    Unverified facts are left out, so they can never move the score.
    """
    by_name = {}
    for fact in facts:
        if fact.evidence_status == EvidenceStatus.VERIFIED:
            by_name[fact.name] = fact
    return by_name


def as_number(value: JsonValue | list[int] | str, rule_id: str) -> float:
    """Return a value as a number, for the comparing operators.

    Raises:
        PolicyError: the value is not a number, so the rule compares the wrong
            kind of fact; this is a mistake in the policy file.
    """
    # bool is a kind of int in Python, but true/false is not a number to compare.
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise PolicyError(f"rule {rule_id} compares {value!r}, which is not a number")
    return value


def rule_matches(rule: ScoringRule | EligibilityRule, fact_value: JsonValue) -> bool:
    """Say whether a fact's value matches a rule's operator and value.

    A fact with no value, such as an unrated car's safety rating, matches nothing.
    """
    if fact_value is None:
        return False
    if rule.operator == Operator.EQ:
        return fact_value == rule.value
    number = as_number(fact_value, rule.id)
    if rule.operator == Operator.BETWEEN:
        if not isinstance(rule.value, list) or len(rule.value) != 2:
            raise PolicyError(f"rule {rule.id} needs a [low, high] value")
        return rule.value[0] <= number <= rule.value[1]
    limit = as_number(rule.value, rule.id)
    if rule.operator == Operator.LT:
        return number < limit
    if rule.operator == Operator.LTE:
        return number <= limit
    if rule.operator == Operator.GT:
        return number > limit
    return number >= limit


def rule_points(rule: ScoringRule, fact_value: JsonValue) -> int:
    """Return the points a matching rule gives: once, or once per event up to a cap."""
    if not rule.per_count:
        return rule.points
    count = int(as_number(fact_value, rule.id))
    points = rule.points * count
    if rule.max_points is not None and points > rule.max_points:
        points = rule.max_points
    return points


def apply_rules(rules: list[ScoringRule], by_name: dict[str, Fact]) -> list[RiskFactor]:
    """Return one risk factor per rule that matches, in the policy's order."""
    factors: list[RiskFactor] = []
    for rule in rules:
        if rule.fact not in by_name:
            continue
        fact = by_name[rule.fact]
        if not rule_matches(rule, fact.value):
            continue
        factors.append(
            RiskFactor(
                factor_id=f"RF-{len(factors) + 1:02d}",
                rule_id=rule.id,
                label=rule.label,
                points=rule_points(rule, fact.value),
                input_fact_ids=[fact.fact_id],
                # Copied from the fact, so the score traces back to a record field.
                evidence=fact.evidence,
                evidence_status=fact.evidence_status,
            )
        )
    return factors


def apply_eligibility_rules(
    rules: list[EligibilityRule], by_name: dict[str, Fact]
) -> list[EligibilityHit]:
    """Return the knockout or refer rules that match, in the policy's order."""
    hits = []
    for rule in rules:
        if rule.fact not in by_name:
            continue
        fact = by_name[rule.fact]
        if rule_matches(rule, fact.value):
            hits.append(
                EligibilityHit(
                    rule_id=rule.id,
                    label=rule.label,
                    input_fact_ids=[fact.fact_id],
                    evidence=fact.evidence,
                    evidence_status=fact.evidence_status,
                )
            )
    return hits


def band_for(score: int, bands: Bands) -> RiskBand:
    """Return the band a score falls in."""
    if score <= bands.approve_max:
        return RiskBand.APPROVE
    if score >= bands.deny_min:
        return RiskBand.DENY
    return RiskBand.REFER


def is_borderline(score: int, bands: Bands) -> bool:
    """Say whether a score is within the margin of the refer band (gate G5).

    With the illustrative policy that is 37-39 (just below it) or 65-67 (just above).
    """
    margin = bands.borderline_margin
    just_below = bands.approve_max - margin < score <= bands.approve_max
    just_above = bands.deny_min <= score < bands.deny_min + margin
    return just_below or just_above


def missing_inputs(policy: UnderwritingPolicy, by_name: dict[str, Fact]) -> list[str]:
    """List the facts any rule needs that this case does not have, sorted by name.

    A missing input is shown to the reviewer, never treated as zero risk.
    """
    needed = []
    for rule in policy.rules:
        needed.append(rule.fact)
    for eligibility_rule in policy.knockouts + policy.refer_rules:
        needed.append(eligibility_rule.fact)
    missing = []
    for name in needed:
        if name not in by_name and name not in missing:
            missing.append(name)
    return sorted(missing)


def score_facts(facts: list[Fact], policy: UnderwritingPolicy) -> RiskAssessment:
    """Score a case: base points plus every matching rule, kept inside the limits."""
    by_name = verified_facts_by_name(facts)
    factors = apply_rules(policy.rules, by_name)
    total = policy.score.base
    for factor in factors:
        total = total + factor.points
    score = max(policy.score.min, min(total, policy.score.max))
    return RiskAssessment(
        score=score,
        band=band_for(score, policy.bands),
        base_points=policy.score.base,
        factors=factors,
        knockouts=apply_eligibility_rules(policy.knockouts, by_name),
        referrals=apply_eligibility_rules(policy.refer_rules, by_name),
        missing_inputs=missing_inputs(policy, by_name),
        policy_version=policy.meta.policy_version,
    )
