"""The real synthetic dataset: good files load, broken files fail, and the
hand-computed expected scores agree with the policy."""

import json

import pytest
from pydantic import ValidationError

from src.evidence.dataset import SOURCE_FILES, check_dataset, check_source_file
from src.rules.policy import UnderwritingPolicy, load_policy
from src.schemas.application import RawApplication
from src.schemas.common import AgentName
from src.schemas.risk import RiskBand
from src.schemas.scenario import FaultPlan, Scenario, ScenarioCatalogue
from tests.helpers import POLICY_PATH, SYNTHETIC_DIR

APPLICATION_FILES = sorted((SYNTHETIC_DIR / "applications").glob("*.json"))
VIN_VALUES = {
    "A": 1, "B": 2, "C": 3, "D": 4, "E": 5, "F": 6, "G": 7, "H": 8, "J": 1, "K": 2,
    "L": 3, "M": 4, "N": 5, "P": 7, "R": 9, "S": 2, "T": 3, "U": 4, "V": 5, "W": 6,
    "X": 7, "Y": 8, "Z": 9,
}  # fmt: skip
VIN_WEIGHTS = [8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2]


def load_catalogue() -> ScenarioCatalogue:
    """Load scenarios.json."""
    data = json.loads((SYNTHETIC_DIR / "scenarios.json").read_text())
    return ScenarioCatalogue.model_validate(data)


def vin_check_digit(vin: str) -> str:
    """Work out the check digit of a VIN (49 CFR 565.15)."""
    total = 0
    for position in range(17):
        character = vin[position]
        if character.isdigit():
            value = int(character)
        else:
            value = VIN_VALUES[character]
        total = total + value * VIN_WEIGHTS[position]
    remainder = total % 11
    if remainder == 10:
        return "X"
    return str(remainder)


def hand_computed_total(scenario: Scenario, policy: UnderwritingPolicy) -> int:
    """Add the expected factors to the base score and keep it inside the range."""
    total = policy.score.base
    for factor in scenario.expected.factors:
        total = total + factor.points
    if total < policy.score.min:
        return policy.score.min
    if total > policy.score.max:
        return policy.score.max
    return total


def band_for(score: int, policy: UnderwritingPolicy) -> RiskBand:
    """Return the band a score falls in."""
    if score <= policy.bands.approve_max:
        return RiskBand.APPROVE
    if score >= policy.bands.deny_min:
        return RiskBand.DENY
    return RiskBand.REFER


def scored_scenarios() -> list[Scenario]:
    """Return the scenarios that reach risk scoring."""
    scenarios = []
    for scenario in load_catalogue().scenarios:
        if scenario.expected.score is not None:
            scenarios.append(scenario)
    return scenarios


@pytest.mark.parametrize("path", APPLICATION_FILES, ids=lambda path: path.stem)
def test_application_file_is_structurally_valid(path):
    data = json.loads(path.read_text())

    application = RawApplication.model_validate(data)

    assert application.application_id == path.stem


def test_there_are_twelve_application_files():
    assert len(APPLICATION_FILES) == 12


@pytest.mark.parametrize("file_name", list(SOURCE_FILES))
def test_source_file_is_valid(file_name):
    path = SYNTHETIC_DIR / "sources" / file_name

    problems = check_source_file(path, SOURCE_FILES[file_name])

    assert problems == []


def test_catalogue_has_the_thirteen_scenarios_in_order():
    catalogue = load_catalogue()

    scenario_ids = []
    for scenario in catalogue.scenarios:
        scenario_ids.append(scenario.scenario_id)

    expected_ids = []
    for number in range(1, 14):
        expected_ids.append(f"SCN-{number:02d}")
    assert scenario_ids == expected_ids


def test_scn07_fault_plan_times_out_risk_scoring_twice():
    scenario = load_catalogue().scenarios[6]

    assert scenario.fault_plan == FaultPlan(agent=AgentName.RISK_SCORING, timeouts=2)


def test_scn08_fault_plan_times_out_every_one_of_three_attempts():
    scenario = load_catalogue().scenarios[7]

    assert scenario.fault_plan == FaultPlan(agent=AgentName.RISK_SCORING, timeouts=3)


def test_truncated_payload_is_not_valid_json():
    text = (SYNTHETIC_DIR / "invalid/truncated_payload.json").read_text()

    with pytest.raises(json.JSONDecodeError):
        json.loads(text)


def test_wrong_types_payload_fails_with_field_paths():
    data = json.loads((SYNTHETIC_DIR / "invalid/wrong_types.json").read_text())

    with pytest.raises(ValidationError) as caught:
        RawApplication.model_validate(data)

    paths = []
    for error in caught.value.errors():
        paths.append(error["loc"])
    assert ("applicant",) in paths
    assert ("vehicle", "annual_mileage") in paths


def test_whole_dataset_has_no_problems():
    problems = check_dataset(SYNTHETIC_DIR)

    assert problems == []


@pytest.mark.parametrize("scenario", scored_scenarios(), ids=lambda s: s.scenario_id)
def test_expected_score_matches_hand_computed_factors(scenario):
    policy = load_policy(POLICY_PATH)

    total = hand_computed_total(scenario, policy)

    assert total == scenario.expected.score
    assert band_for(total, policy) == scenario.expected.band


@pytest.mark.parametrize("scenario", scored_scenarios(), ids=lambda s: s.scenario_id)
def test_expected_factor_points_follow_the_policy_rules(scenario):
    policy = load_policy(POLICY_PATH)
    rules_by_id = {}
    for rule in policy.rules:
        rules_by_id[rule.id] = rule

    for factor in scenario.expected.factors:
        assert factor.rule_id in rules_by_id
        rule = rules_by_id[factor.rule_id]
        if rule.per_count:
            assert factor.points % rule.points == 0
            if rule.max_points is not None:
                assert factor.points <= rule.max_points
        else:
            assert factor.points == rule.points


def test_expected_knockouts_exist_in_the_policy():
    policy = load_policy(POLICY_PATH)
    knockout_ids = []
    for knockout in policy.knockouts:
        knockout_ids.append(knockout.id)

    for scenario in load_catalogue().scenarios:
        for knockout_id in scenario.expected.knockouts:
            assert knockout_id in knockout_ids


def test_unscored_scenarios_expect_no_factors():
    for scenario in load_catalogue().scenarios:
        if scenario.expected.score is None:
            assert scenario.expected.factors == []
            assert scenario.expected.band is None


def test_every_registry_vin_has_a_valid_check_digit():
    records = json.loads((SYNTHETIC_DIR / "sources/vehicle_registry.json").read_text())

    for record in records:
        vin = record["vin"]
        assert vin[8] == vin_check_digit(vin), vin
