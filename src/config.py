"""Every tunable parameter of the application, with its default, in one place."""

from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# The repo root, so the env file and data paths work from whichever folder a script
# is started in.
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# The effort levels the Claude API accepts. As a Literal, Pydantic rejects any
# other word when the settings load, so a typo fails at startup, not mid-case.
Effort = Literal["low", "medium", "high", "xhigh", "max"]

# The log levels this project uses; any other word fails when the settings load.
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]

# "fake" answers offline at no cost; "foundry" calls Claude. As a Literal, a typo
# such as "Fake" fails at startup instead of making paid calls outside the cap.
LlmMode = Literal["foundry", "fake"]

# An agent's primary model. A typo fails at startup, not halfway through a case.
AgentModel = Literal["sonnet", "opus"]


class Settings(BaseSettings):
    """All tunable parameters.

    Edit the defaults here. A value in the project's env file replaces a default,
    and a real environment variable replaces both. Variable names are the field
    names in capitals, for example OPUS_DEPLOYMENT.
    """

    # pydantic-settings reads the env file and the environment and lets them replace
    # these defaults. Its built-in order is: environment variable, then env file,
    # then the default written here.
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    # LLM
    # "foundry" or "fake" (fake = no network, used by CI)
    llm_mode: LlmMode = "foundry"
    # The two Foundry deployment names, passed to the SDK as `model`.
    opus_deployment: str = "claude-opus-5"
    sonnet_deployment: str = "claude-sonnet-5"
    # Each agent's primary model: "sonnet" or "opus". The last retry attempt uses
    # the other model, so one slow or overloaded deployment does not fail a case
    # (ADR-0005).
    model_intake: AgentModel = "sonnet"
    model_enrichment: AgentModel = "sonnet"
    model_risk_scoring: AgentModel = "sonnet"
    model_recommendation: AgentModel = "opus"
    # "api_key" or "entra_id"
    auth_mode: str = "api_key"
    # These two names match the variables the Anthropic SDK documents for Foundry.
    anthropic_foundry_resource: str = ""
    # Secret: set it in the env file, never here.
    anthropic_foundry_api_key: SecretStr | None = None
    llm_timeout_seconds: float = 90.0
    llm_max_tokens: int = 16000
    effort_intake: Effort = "low"
    effort_enrichment: Effort = "low"
    effort_risk_scoring: Effort = "medium"
    effort_recommendation: Effort = "medium"

    # Retry-then-escalate (PRD K, N). LangGraph's RetryPolicy reads these.
    max_attempts: int = 3
    # Wait before the first retry; each later wait is the previous one times
    # retry_backoff_factor, but never longer than retry_max_seconds.
    retry_initial_seconds: float = 1.0
    retry_backoff_factor: float = 2.0
    retry_max_seconds: float = 10.0
    # Adds a random 0 to 1 second to each wait, so cases that failed together
    # do not all retry at the same moment. Tests turn it off to stay fast.
    retry_jitter: bool = True

    # Batch runs; kept low so a batch stays inside the Foundry rate limits.
    batch_concurrency: int = 2

    # Prices in USD per million tokens, one set per model, because each call is
    # priced by the deployment that answered it. Cache prices return with prompt
    # caching (add-on A5).
    # Source: platform.claude.com/docs/en/about-claude/pricing (checked 2026-12-01)
    opus_price_input_per_mtok: float = 5.00
    opus_price_output_per_mtok: float = 25.00
    sonnet_price_input_per_mtok: float = 2.00
    sonnet_price_output_per_mtok: float = 10.00
    # US Data Zone deployments are billed above the standard prices.
    us_data_zone: bool = False
    us_data_zone_price_multiplier: float = 1.1
    # Project spending cap in USD. Live cases stop starting once the measured live
    # spend recorded in the case store reaches it (PRD M.5). Sized as if every agent
    # used Opus 5.
    max_budget_usd: float = 350.0

    # Paths
    policy_path: Path = PROJECT_ROOT / "data/policy/underwriting_policy.toml"
    synthetic_data_dir: Path = PROJECT_ROOT / "data/synthetic"
    database_path: Path = PROJECT_ROOT / "data/runtime/underwriting.sqlite"
    log_path: Path = PROJECT_ROOT / "data/runtime/app.log"

    # Logging: messages below this level are not written.
    log_level: LogLevel = "INFO"

    # Tracing
    langsmith_tracing: bool = False
    langsmith_project: str = "underwriting-pipeline"
    # Where traces are sent; EU accounts use https://eu.api.smith.langchain.com.
    langsmith_endpoint: str = "https://api.smith.langchain.com"
    # Secret: set it in the env file, never here.
    langsmith_api_key: SecretStr | None = None


def deployment_for(settings: Settings, model: str) -> str:
    """Return the Foundry deployment name for a model setting, "sonnet" or "opus".

    Raises:
        ValueError: the model is neither, for example a typo in MODEL_INTAKE.
    """
    if model == "sonnet":
        return settings.sonnet_deployment
    if model == "opus":
        return settings.opus_deployment
    raise ValueError(f"unknown model {model}; use sonnet or opus")


def deployment_for_attempt(settings: Settings, model: str, attempt: int) -> str:
    """Return the deployment one attempt of an agent calls (ADR-0005).

    Every attempt uses the agent's own model, except the last of several, which
    uses the other model, so one slow or overloaded deployment does not fail the
    case. With max_attempts 1 the only attempt is a first try, not a retry, so it
    uses the agent's own model.

    Args:
        settings: the deployment names and max_attempts.
        model: the agent's primary model, "sonnet" or "opus".
        attempt: LangGraph's attempt number for the node: 1, 2, 3 ...

    Raises:
        ValueError: the model is neither "sonnet" nor "opus".
    """
    if attempt == 1 or attempt < settings.max_attempts:
        return deployment_for(settings, model)
    if model == "sonnet":
        return settings.opus_deployment
    if model == "opus":
        return settings.sonnet_deployment
    raise ValueError(f"unknown model {model}; use sonnet or opus")


def load_settings() -> Settings:
    """Create the settings once at program start; callers pass them down explicitly."""
    return Settings()
