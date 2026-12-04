"""The cost of one LLM call, from the deployment that answered and its tokens (M.3).

Phase 5 needs it for the spending cap; Phase 7 builds the cost report on top of it.
"""

from src.config import Settings


def call_cost_usd(
    settings: Settings, deployment: str, input_tokens: int, output_tokens: int
) -> float:
    """Return the price of one call in USD.

    cost = (input x input price + output x output price) / 1,000,000, priced by the
    deployment that answered, because the last attempt may use the other model.

    Raises:
        ValueError: the deployment is neither the Opus nor the Sonnet one.
    """
    if deployment == settings.opus_deployment:
        input_price = settings.opus_price_input_per_mtok
        output_price = settings.opus_price_output_per_mtok
    elif deployment == settings.sonnet_deployment:
        input_price = settings.sonnet_price_input_per_mtok
        output_price = settings.sonnet_price_output_per_mtok
    else:
        raise ValueError(f"no prices for deployment {deployment}")
    cost = (input_tokens * input_price + output_tokens * output_price) / 1_000_000
    if settings.us_data_zone:
        cost = cost * settings.us_data_zone_price_multiplier
    return cost


def call_cost_parts_usd(
    settings: Settings, deployment: str, input_tokens: int, output_tokens: int
) -> list[float]:
    """Return the price of one call's input and of its output, in USD, in that order.

    Raises:
        ValueError: the deployment is neither the Opus nor the Sonnet one.
    """
    raise NotImplementedError
