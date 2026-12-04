from pathlib import Path

import pytest
from pydantic import ValidationError

from src.config import PROJECT_ROOT, Settings, deployment_for, deployment_for_attempt


def clear_settings_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove every Settings variable from the environment so only test inputs count."""
    for field_name in Settings.model_fields:
        monkeypatch.delenv(field_name.upper(), raising=False)


def write_env_file(folder: Path, text: str) -> Path:
    """Write a temporary env file and return its path."""
    env_file = folder / "test.env"
    env_file.write_text(text)
    return env_file


def test_defaults_load_when_no_env_file(monkeypatch):
    clear_settings_env(monkeypatch)

    settings = Settings(_env_file=None)

    assert settings.opus_deployment == "claude-opus-5"
    assert settings.sonnet_deployment == "claude-sonnet-5"
    assert settings.max_attempts == 3


def test_default_agent_models_follow_adr_0005(monkeypatch):
    clear_settings_env(monkeypatch)

    settings = Settings(_env_file=None)

    assert settings.model_intake == "sonnet"
    assert settings.model_enrichment == "sonnet"
    assert settings.model_risk_scoring == "sonnet"
    assert settings.model_recommendation == "opus"


def test_default_spending_cap_is_350_usd(monkeypatch):
    clear_settings_env(monkeypatch)

    settings = Settings(_env_file=None)

    assert settings.max_budget_usd == 350.0


def test_env_file_overrides_default(monkeypatch, tmp_path):
    clear_settings_env(monkeypatch)
    env_file = write_env_file(tmp_path, "OPUS_DEPLOYMENT=from-env-file\n")

    settings = Settings(_env_file=env_file)

    assert settings.opus_deployment == "from-env-file"


def test_environment_variable_overrides_env_file(monkeypatch, tmp_path):
    clear_settings_env(monkeypatch)
    env_file = write_env_file(tmp_path, "OPUS_DEPLOYMENT=from-env-file\n")
    monkeypatch.setenv("OPUS_DEPLOYMENT", "from-environment")

    settings = Settings(_env_file=env_file)

    assert settings.opus_deployment == "from-environment"


def test_secrets_default_to_none(monkeypatch):
    clear_settings_env(monkeypatch)

    settings = Settings(_env_file=None)

    assert settings.anthropic_foundry_api_key is None
    assert settings.langsmith_api_key is None


def test_default_paths_are_under_project_root(monkeypatch):
    clear_settings_env(monkeypatch)

    settings = Settings(_env_file=None)

    assert settings.policy_path.is_relative_to(PROJECT_ROOT)
    assert settings.database_path.is_relative_to(PROJECT_ROOT)


def test_unknown_effort_value_is_rejected(monkeypatch):
    # The SDK accepts only low, medium, high, xhigh and max, so a typo in the env
    # file fails at startup instead of as a 400 from Foundry mid-case.
    clear_settings_env(monkeypatch)
    monkeypatch.setenv("EFFORT_INTAKE", "lowest")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_deployment_for_sonnet_is_the_sonnet_deployment(monkeypatch):
    clear_settings_env(monkeypatch)
    settings = Settings(_env_file=None, sonnet_deployment="my-sonnet")

    deployment = deployment_for(settings, "sonnet")

    assert deployment == "my-sonnet"


def test_deployment_for_opus_is_the_opus_deployment(monkeypatch):
    clear_settings_env(monkeypatch)
    settings = Settings(_env_file=None, opus_deployment="my-opus")

    deployment = deployment_for(settings, "opus")

    assert deployment == "my-opus"


def test_deployment_for_unknown_model_raises_value_error(monkeypatch):
    clear_settings_env(monkeypatch)
    settings = Settings(_env_file=None)

    with pytest.raises(ValueError):
        deployment_for(settings, "haiku")


def test_deployment_for_attempt_first_attempt_uses_the_primary_model(monkeypatch):
    clear_settings_env(monkeypatch)
    settings = Settings(_env_file=None, max_attempts=3, sonnet_deployment="my-sonnet")

    deployment = deployment_for_attempt(settings, "sonnet", 1)

    assert deployment == "my-sonnet"


def test_deployment_for_attempt_middle_attempt_uses_the_primary_model(monkeypatch):
    clear_settings_env(monkeypatch)
    settings = Settings(_env_file=None, max_attempts=3, sonnet_deployment="my-sonnet")

    deployment = deployment_for_attempt(settings, "sonnet", 2)

    assert deployment == "my-sonnet"


def test_deployment_for_attempt_last_attempt_of_sonnet_uses_opus(monkeypatch):
    clear_settings_env(monkeypatch)
    settings = Settings(_env_file=None, max_attempts=3, opus_deployment="my-opus")

    deployment = deployment_for_attempt(settings, "sonnet", 3)

    assert deployment == "my-opus"


def test_deployment_for_attempt_last_attempt_of_opus_uses_sonnet(monkeypatch):
    clear_settings_env(monkeypatch)
    settings = Settings(_env_file=None, max_attempts=3, sonnet_deployment="my-sonnet")

    deployment = deployment_for_attempt(settings, "opus", 3)

    assert deployment == "my-sonnet"


def test_deployment_for_attempt_single_attempt_uses_the_primary_model(monkeypatch):
    clear_settings_env(monkeypatch)
    settings = Settings(_env_file=None, max_attempts=1, opus_deployment="my-opus")

    deployment = deployment_for_attempt(settings, "opus", 1)

    assert deployment == "my-opus"


def test_deployment_for_attempt_unknown_model_raises_value_error(monkeypatch):
    clear_settings_env(monkeypatch)
    settings = Settings(_env_file=None, max_attempts=3)

    with pytest.raises(ValueError):
        deployment_for_attempt(settings, "haiku", 3)


def test_default_log_level_is_info(monkeypatch):
    clear_settings_env(monkeypatch)

    settings = Settings(_env_file=None)

    assert settings.log_level == "INFO"


def test_unknown_log_level_fails_when_settings_load(monkeypatch):
    clear_settings_env(monkeypatch)
    monkeypatch.setenv("LOG_LEVEL", "LOUD")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_unknown_llm_mode_fails_when_settings_load(monkeypatch):
    # A typo such as "Fake" would otherwise make paid calls outside the cap.
    clear_settings_env(monkeypatch)
    monkeypatch.setenv("LLM_MODE", "Fake")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_unknown_agent_model_fails_when_settings_load(monkeypatch):
    clear_settings_env(monkeypatch)
    monkeypatch.setenv("MODEL_ENRICHMENT", "sonet")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)
