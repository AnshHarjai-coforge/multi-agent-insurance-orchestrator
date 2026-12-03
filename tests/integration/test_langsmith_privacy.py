"""LangSmith receives the shape of a run but no case data (Phase 5 decision).

Every test sends to a local stand-in server, so nothing leaves the machine.
"""

import langsmith
import pytest
from anthropic.types import Message
from langsmith import Client

from src.llm.client import FoundryLLMClient
from src.observability.langsmith_setup import make_langsmith_client
from src.schemas.common import AgentName
from src.service.build import Components
from src.service.case_service import submit_case
from tests.helpers import (
    FIXED_TIME,
    FixedClock,
    SampleOutput,
    load_scenario_raw,
    make_components,
    make_settings,
    offline_llm,
    stand_in_url,
    start_langsmith_stand_in,
)

# SCN-01's personal values (APP-1001). The ZIP is left out: five digits can turn
# up by chance inside a run ID.
PERSONAL_VALUES = [
    "Margaret",
    "Chen",
    "1979-04-18",
    "XC209114",
    "4410 Bramble Way",
    "Dublin",
    "4T1C11AK8NU612345",
]


@pytest.fixture
def stand_in():
    """Run a local LangSmith stand-in for one test."""
    server = start_langsmith_stand_in()
    yield server
    server.shutdown()


def _hiding_client(server):
    """Return the project's LangSmith client, sending to the stand-in."""
    settings = make_settings(
        langsmith_tracing=True,
        langsmith_api_key="test-key",
        langsmith_endpoint=stand_in_url(server),
    )
    return make_langsmith_client(settings)


def _with_client(tmp_path, client):
    """Return run parts on a fresh store that trace to the given client."""
    parts = make_components(tmp_path)
    return Components(parts.store, parts.sources, parts.policy, client)


def _submit_scn01(components):
    """Run SCN-01 offline through the service; return the case record."""
    clock = FixedClock([FIXED_TIME] * 50)
    raw = load_scenario_raw("SCN-01")
    return submit_case(raw, "SCN-01", offline_llm(), components, make_settings(), clock)


def _sent_text(server, client):
    """Wait until the client has sent everything; return all bodies as text."""
    client.flush()
    return b"\n".join(server.bodies).decode("utf-8", errors="replace")


def _found(text, values):
    """Return the values that appear in the text."""
    found = []
    for value in values:
        if value in text:
            found.append(value)
    return found


class _FakeSDK:
    """Stands in for the AnthropicFoundry client and answers one fixed message."""

    def __init__(self):
        self.messages = self

    def create(self, **request):
        message = Message.model_validate(
            {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-5",
                "content": [
                    {"type": "text", "text": '{"summary": "ok", "flagged": false}'}
                ],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 1200, "output_tokens": 340},
            }
        )
        message._request_id = "req_1"
        return message


def _traced_foundry_call(client):
    """Make one Foundry call through a fake SDK with LangSmith tracing on."""
    llm = FoundryLLMClient(_FakeSDK(), max_tokens=1000)
    with langsmith.tracing_context(enabled=True, client=client, project_name="test"):
        llm.complete(
            AgentName.INTAKE,
            "claude-sonnet-5",
            "low",
            "You are the intake agent.",
            "[NAME_1] commutes daily.",
            SampleOutput,
        )


# ---------- the graph run ----------


def test_langsmith_without_hiding_would_receive_the_applicants_name(tmp_path, stand_in):
    # Sanity check of the stand-in: this is the leak the hiding prevents.
    client = Client(api_url=stand_in_url(stand_in), api_key="test-key")

    _submit_scn01(_with_client(tmp_path, client))

    assert "Margaret" in _sent_text(stand_in, client)


def test_langsmith_receives_no_personal_value_of_the_case(tmp_path, stand_in):
    client = _hiding_client(stand_in)

    _submit_scn01(_with_client(tmp_path, client))

    assert _found(_sent_text(stand_in, client), PERSONAL_VALUES) == []


def test_langsmith_receives_the_run_name_of_the_case(tmp_path, stand_in):
    client = _hiding_client(stand_in)

    record = _submit_scn01(_with_client(tmp_path, client))

    assert f"underwrite {record.case_id}" in _sent_text(stand_in, client)


def test_submit_case_stores_the_root_run_id_it_sent_to_langsmith(tmp_path, stand_in):
    client = _hiding_client(stand_in)

    record = _submit_scn01(_with_client(tmp_path, client))

    assert record.langsmith_run_id in _sent_text(stand_in, client)


def test_submit_case_with_langsmith_unreachable_still_finishes(tmp_path):
    # Port 9 is closed, so every send fails; the run must not notice.
    settings = make_settings(
        langsmith_tracing=True,
        langsmith_api_key="test-key",
        langsmith_endpoint="http://127.0.0.1:9",
    )
    components = _with_client(tmp_path, make_langsmith_client(settings))

    record = _submit_scn01(components)

    assert record.final_state["enrichment"] != {}


# ---------- the traced model call ----------


def test_traced_foundry_call_sends_its_token_usage(stand_in):
    client = _hiding_client(stand_in)

    _traced_foundry_call(client)

    assert '"total_tokens"' in _sent_text(stand_in, client)


def test_traced_foundry_call_sends_the_labelled_prompt(stand_in):
    client = _hiding_client(stand_in)

    _traced_foundry_call(client)

    assert "[NAME_1] commutes daily." in _sent_text(stand_in, client)
