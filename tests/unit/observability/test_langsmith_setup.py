import pytest

from src.observability.langsmith_setup import keep_shown_keys, make_langsmith_client
from tests.helpers import make_settings

PROMPT = {"system": "You are the intake agent.", "user": "[NAME_1] commutes daily."}

# ---------- keep_shown_keys ----------


def test_keep_shown_keys_drops_the_submitted_application():
    shown = keep_shown_keys({"application_raw": {"applicant": {"last_name": "Chen"}}})

    assert shown == {}


def test_keep_shown_keys_drops_an_agent_result_slot():
    shown = keep_shown_keys({"intake": {"processability": "FULL"}})

    assert shown == {}


def test_keep_shown_keys_keeps_the_labelled_prompt():
    shown = keep_shown_keys(PROMPT)

    assert shown == PROMPT


def test_keep_shown_keys_keeps_the_token_usage():
    usage = {"input_tokens": 1_000, "output_tokens": 200, "total_tokens": 1_200}

    shown = keep_shown_keys({"usage_metadata": usage})

    assert shown == {"usage_metadata": usage}


def test_keep_shown_keys_does_not_change_its_input():
    data = {"application_raw": {}, "user": "[NAME_1] commutes daily."}

    keep_shown_keys(data)

    assert data == {"application_raw": {}, "user": "[NAME_1] commutes daily."}


# ---------- make_langsmith_client ----------


def test_make_langsmith_client_with_tracing_off_returns_none():
    client = make_langsmith_client(make_settings(langsmith_tracing=False))

    assert client is None


def test_make_langsmith_client_with_tracing_on_and_no_key_raises_value_error():
    settings = make_settings(langsmith_tracing=True, langsmith_api_key=None)

    with pytest.raises(ValueError):
        make_langsmith_client(settings)


def test_make_langsmith_client_sends_to_the_endpoint_setting():
    settings = make_settings(
        langsmith_tracing=True,
        langsmith_api_key="test-key",
        langsmith_endpoint="http://127.0.0.1:9",
    )

    client = make_langsmith_client(settings)

    assert client.api_url == "http://127.0.0.1:9"
