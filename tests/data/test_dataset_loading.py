"""Reading one scenario, or its application, from the synthetic dataset."""

import pytest

from src.evidence.dataset import load_scenario, load_scenario_application
from tests.helpers import SYNTHETIC_DIR, load_application_raw


def test_load_scenario_application_returns_the_scenarios_application():
    application = load_scenario_application(SYNTHETIC_DIR, "SCN-04")

    assert application == load_application_raw("APP-1004")


def test_load_scenario_application_two_scenarios_can_share_an_application():
    application = load_scenario_application(SYNTHETIC_DIR, "SCN-08")

    assert application == load_application_raw("APP-1007")


def test_load_scenario_application_unknown_scenario_raises_value_error():
    with pytest.raises(ValueError):
        load_scenario_application(SYNTHETIC_DIR, "SCN-99")


def test_load_scenario_returns_the_scenario_with_that_id():
    scenario = load_scenario(SYNTHETIC_DIR, "SCN-04")

    assert scenario.expected.outcome == "REFER"


def test_load_scenario_unknown_scenario_raises_value_error():
    with pytest.raises(ValueError):
        load_scenario(SYNTHETIC_DIR, "SCN-99")
