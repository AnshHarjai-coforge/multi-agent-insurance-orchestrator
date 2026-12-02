"""Live smoke test: one small structured call to each Foundry deployment.

Costs money, so it is opt-in only: `uv run pytest -m live -s` (the -s shows the
printed token counts). It makes exactly two calls, one per deployment, shared by
every test below.

This is the one place tests read the real .env (Phase 3 decision), because it
needs the owner's Foundry credentials. Without them, every test is skipped.
"""

import pytest

from src.config import load_settings
from src.llm.client import make_foundry_client
from src.schemas.common import AgentName
from tests.helpers import SampleOutput

pytestmark = pytest.mark.live

SYSTEM = "You summarise what a driver says about how they use their car."
USER = (
    "Statement: 'I drive to work every day and never had an accident.' "
    "Give a one-sentence summary. Set flagged to false."
)


@pytest.fixture(scope="module", params=["sonnet", "opus"])
def live_result(request):
    """Make one real call to the Sonnet or Opus deployment and keep its result."""
    settings = load_settings()
    if settings.anthropic_foundry_api_key is None:
        pytest.skip("ANTHROPIC_FOUNDRY_API_KEY is not set in .env")
    if settings.anthropic_foundry_resource == "":
        pytest.skip("ANTHROPIC_FOUNDRY_RESOURCE is not set in .env")
    deployment = settings.sonnet_deployment
    if request.param == "opus":
        deployment = settings.opus_deployment
    client = make_foundry_client(
        auth_mode=settings.auth_mode,
        resource=settings.anthropic_foundry_resource,
        api_key=settings.anthropic_foundry_api_key,
        timeout_seconds=settings.llm_timeout_seconds,
        max_tokens=settings.llm_max_tokens,
    )

    result = client.complete(
        agent=AgentName.INTAKE,
        deployment=deployment,
        effort="low",
        system=SYSTEM,
        user=USER,
        output_type=SampleOutput,
    )

    print(
        f"\n{result.deployment}: {result.input_tokens} input tokens, "
        f"{result.output_tokens} output tokens, {result.duration_ms} ms, "
        f"stop_reason={result.stop_reason}, request_id={result.request_id}"
    )
    return result


def test_real_call_returns_the_requested_model(live_result):
    assert isinstance(live_result.output, SampleOutput)


def test_real_call_follows_the_instruction_in_the_prompt(live_result):
    assert live_result.output.flagged is False


def test_real_call_reports_input_tokens(live_result):
    assert live_result.input_tokens > 0


def test_real_call_reports_output_tokens(live_result):
    assert live_result.output_tokens > 0


def test_real_call_ends_its_turn(live_result):
    assert live_result.stop_reason == "end_turn"


def test_real_call_has_a_request_id(live_result):
    assert live_result.request_id is not None
