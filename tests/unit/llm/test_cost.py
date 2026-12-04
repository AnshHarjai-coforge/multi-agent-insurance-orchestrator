import pytest

from src.llm.cost import call_cost_parts_usd, call_cost_usd
from tests.helpers import make_settings

# ---------- call_cost_usd ----------


def test_call_cost_usd_prices_sonnet_input_and_output_per_million_tokens():
    cost = call_cost_usd(make_settings(), "claude-sonnet-5", 1_000_000, 1_000_000)

    assert cost == pytest.approx(12.0)


def test_call_cost_usd_prices_opus_input_and_output_per_million_tokens():
    cost = call_cost_usd(make_settings(), "claude-opus-5", 1_000, 200)

    assert cost == pytest.approx(0.01)


def test_call_cost_usd_in_the_us_data_zone_applies_the_multiplier():
    settings = make_settings(us_data_zone=True)

    cost = call_cost_usd(settings, "claude-opus-5", 1_000, 200)

    assert cost == pytest.approx(0.011)


def test_call_cost_usd_unknown_deployment_raises_value_error():
    with pytest.raises(ValueError):
        call_cost_usd(make_settings(), "claude-haiku-9", 1_000, 200)


# ---------- call_cost_parts_usd ----------


def test_call_cost_parts_usd_prices_input_and_output_apart():
    parts = call_cost_parts_usd(make_settings(), "claude-opus-5", 1_000, 200)

    assert parts == pytest.approx([0.005, 0.005])


def test_call_cost_parts_usd_in_the_us_data_zone_applies_the_multiplier_to_both():
    settings = make_settings(us_data_zone=True)

    parts = call_cost_parts_usd(settings, "claude-sonnet-5", 1_000, 1_000)

    assert parts == pytest.approx([0.0022, 0.011])


def test_call_cost_parts_usd_unknown_deployment_raises_value_error():
    with pytest.raises(ValueError):
        call_cost_parts_usd(make_settings(), "claude-haiku-9", 1_000, 200)
