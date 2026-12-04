"""The cost of one LLM call, from the deployment that answered and its tokens (M.3).

The recorder stores it on each attempt event (the spending cap and the cost report
add those up), and the gateway sends it to LangSmith, which cannot price our
deployment names itself (R6). It lives in src/llm/ so the gateway may import it.
"""

from src.config import Settings


def call_cost_parts_usd(
    settings: Settings, deployment: str, input_tokens: int, output_tokens: int
) -> list[float]:
    """Return the price of one call's input and of its output, in USD, in that order.

    Each part is tokens x price per million tokens / 1,000,000, priced by the
    deployment that answered, because the last attempt may use the other model.
    LangSmith shows the two parts apart, so they are returned apart.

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
    input_cost = input_tokens * input_price / 1_000_000
    output_cost = output_tokens * output_price / 1_000_000
    if settings.us_data_zone:
        input_cost = input_cost * settings.us_data_zone_price_multiplier
        output_cost = output_cost * settings.us_data_zone_price_multiplier
    return [input_cost, output_cost]


def call_cost_usd(
    settings: Settings, deployment: str, input_tokens: int, output_tokens: int
) -> float:
    """Return the price of one call in USD: its input cost plus its output cost.

    Raises:
        ValueError: the deployment is neither the Opus nor the Sonnet one.
    """
    parts = call_cost_parts_usd(settings, deployment, input_tokens, output_tokens)
    return parts[0] + parts[1]
