import pytest

from src.rules.policy import Operator, PolicyError, ScoringRule
from src.rules.scoring import band_for, is_borderline, rule_matches, score_facts
from src.schemas.evidence import EvidenceStatus
from src.schemas.risk import RiskBand
from tests.helpers import make_fact, make_policy


def factor_points(assessment):
    """Return the factors as a plain rule ID -> points dict."""
    points = {}
    for factor in assessment.factors:
        points[factor.rule_id] = factor.points
    return points


def test_no_facts_scores_the_base():
    assessment = score_facts([], make_policy())

    assert assessment.score == 20
    assert assessment.base_points == 20
    assert assessment.factors == []


# One case per scoring rule, each on its own, so a broken rule is named in the output.
@pytest.mark.parametrize(
    "fact_name, value, rule_id, points",
    [
        ("driver_age", 20, "R-DRIVER-UNDER-21", 15),
        ("driver_age", 21, "R-DRIVER-21-TO-24", 8),
        ("driver_age", 24, "R-DRIVER-21-TO-24", 8),
        ("years_licensed", 2, "R-NEW-DRIVER", 5),
        ("minor_violations", 1, "R-MINOR-VIOLATIONS", 6),
        ("major_violations", 2, "R-MAJOR-VIOLATION", 20),
        ("at_fault_accidents", 1, "R-ACCIDENT-AT-FAULT", 12),
        ("other_paid_claims", 1, "R-OTHER-CLAIMS", 2),
        ("vehicle_engine_hp", 400, "R-HIGH-PERFORMANCE", 10),
        ("vehicle_safety_rating", 5, "R-SAFETY-5-STAR", -5),
        ("vehicle_theft_index", 200, "R-HIGH-THEFT-VEHICLE", 5),
        ("territory_risk_tier", "HIGH", "R-TERRITORY-HIGH", 8),
        ("territory_risk_tier", "MEDIUM", "R-TERRITORY-MEDIUM", 3),
        ("annual_mileage", 20001, "R-MILEAGE-HIGH", 6),
        ("annual_mileage", 7499, "R-MILEAGE-LOW", -3),
        ("months_continuous_coverage", 36, "R-CONTINUOUS-COVERAGE", -5),
        ("has_prior_insurance", False, "R-NO-PRIOR-INSURANCE", 8),
    ],
)
def test_each_rule_gives_its_points(fact_name, value, rule_id, points):
    assessment = score_facts([make_fact(fact_name, value)], make_policy())

    assert factor_points(assessment) == {rule_id: points}
    assert assessment.score == 20 + points


@pytest.mark.parametrize(
    "fact_name, value",
    [
        ("driver_age", 25),
        ("years_licensed", 3),
        ("minor_violations", 0),
        ("vehicle_engine_hp", 399),
        ("vehicle_safety_rating", 4),
        ("territory_risk_tier", "LOW"),
        ("annual_mileage", 20000),
        ("annual_mileage", 7500),
        ("months_continuous_coverage", 35),
        ("has_prior_insurance", True),
    ],
)
def test_values_just_outside_a_rule_give_no_points(fact_name, value):
    assessment = score_facts([make_fact(fact_name, value)], make_policy())

    assert assessment.factors == []


def test_per_count_rule_is_capped():
    assessment = score_facts([make_fact("minor_violations", 4)], make_policy())

    assert factor_points(assessment) == {"R-MINOR-VIOLATIONS": 18}


def test_per_count_rule_without_cap_counts_every_event():
    assessment = score_facts([make_fact("at_fault_accidents", 2)], make_policy())

    assert factor_points(assessment) == {"R-ACCIDENT-AT-FAULT": 24}


def test_score_is_clamped_at_100():
    facts = [
        make_fact("driver_age", 19),
        make_fact("major_violations", 1),
        make_fact("minor_violations", 3),
        make_fact("at_fault_accidents", 3),
        make_fact("vehicle_engine_hp", 450),
    ]

    assessment = score_facts(facts, make_policy())

    assert assessment.score == 100
    assert assessment.band == RiskBand.DENY


def test_score_is_clamped_at_0():
    policy = make_policy()
    policy.score.base = 0

    assessment = score_facts([make_fact("vehicle_safety_rating", 5)], policy)

    assert assessment.score == 0


@pytest.mark.parametrize(
    "score, band",
    [
        (39, RiskBand.APPROVE),
        (40, RiskBand.REFER),
        (64, RiskBand.REFER),
        (65, RiskBand.DENY),
    ],
)
def test_band_edges(score, band):
    assert band_for(score, make_policy().bands) == band


@pytest.mark.parametrize(
    "score, borderline",
    [
        (36, False),
        (37, True),
        (39, True),
        (40, False),
        (64, False),
        (65, True),
        (67, True),
        (68, False),
    ],
)
def test_borderline_is_within_3_points_of_the_refer_band(score, borderline):
    assert is_borderline(score, make_policy().bands) == borderline


def test_unverified_fact_is_not_scored_and_counts_as_missing():
    fact = make_fact("at_fault_accidents", 1, status=EvidenceStatus.UNVERIFIED)

    assessment = score_facts([fact], make_policy())

    assert assessment.factors == []
    assert "at_fault_accidents" in assessment.missing_inputs


def test_missing_inputs_lists_every_fact_the_rules_need():
    assessment = score_facts([make_fact("driver_age", 40)], make_policy())

    assert "driver_age" not in assessment.missing_inputs
    assert "license_status" in assessment.missing_inputs
    assert assessment.missing_inputs == sorted(assessment.missing_inputs)


def test_factor_cites_the_fact_behind_it():
    fact = make_fact("at_fault_accidents", 1, fact_id="R-007")

    assessment = score_facts([fact], make_policy())

    factor = assessment.factors[0]
    assert factor.factor_id == "RF-01"
    assert factor.input_fact_ids == ["R-007"]
    assert factor.evidence == fact.evidence


def test_verified_knockout_is_listed():
    assessment = score_facts([make_fact("dui_convictions", 1)], make_policy())

    assert assessment.knockouts[0].rule_id == "K-DUI-60M"


def test_knockout_needs_verified_evidence():
    fact = make_fact("dui_convictions", 1, status=EvidenceStatus.UNVERIFIED)

    assessment = score_facts([fact], make_policy())

    assert assessment.knockouts == []


def test_knockout_does_not_change_the_score():
    assessment = score_facts([make_fact("license_status", "REVOKED")], make_policy())

    assert assessment.knockouts[0].rule_id == "K-LICENSE-REVOKED"
    assert assessment.score == 20


def test_expired_license_is_a_referral():
    assessment = score_facts([make_fact("license_status", "EXPIRED")], make_policy())

    assert assessment.referrals[0].rule_id == "F-LICENSE-EXPIRED"


def test_rule_comparing_text_with_a_number_is_a_policy_error():
    with pytest.raises(PolicyError, match="R-DRIVER-UNDER-21"):
        score_facts([make_fact("driver_age", "young")], make_policy())


def test_assessment_records_the_policy_version():
    assessment = score_facts([], make_policy())

    assert assessment.policy_version == "2026.12-illustrative"


def test_fact_with_no_value_matches_no_rule_and_is_not_missing():
    assessment = score_facts([make_fact("vehicle_safety_rating", None)], make_policy())

    assert assessment.factors == []
    assert "vehicle_safety_rating" not in assessment.missing_inputs


def _rule(operator, value):
    """Return a scoring rule on driver_age with the given operator and value."""
    return ScoringRule(
        id="R-TEST",
        label="test rule",
        fact="driver_age",
        operator=operator,
        value=value,
        points=1,
    )


def test_rule_matches_lte_includes_the_limit():
    matched = rule_matches(_rule(Operator.LTE, 30), 30)

    assert matched is True


def test_rule_matches_between_without_two_values_raises_policy_error():
    with pytest.raises(PolicyError, match="R-TEST needs a \\[low, high\\] value"):
        rule_matches(_rule(Operator.BETWEEN, [21]), 22)
