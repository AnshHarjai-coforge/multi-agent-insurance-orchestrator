"""The shape of one submitted case, as the cases table stores it (PRD G.1, J.1)."""

from datetime import datetime

from pydantic import BaseModel, JsonValue


class CaseRecord(BaseModel):
    """One row of the cases table: who submitted what, and the final case state."""

    # One submission; it runs once, so it is also the run ID.
    case_id: str
    # From the payload. The same application can be submitted more than once.
    application_id: str
    # None when the application came from a JSON file rather than a scenario.
    scenario_id: str | None
    # "foundry" or "fake". Fake runs cost nothing and are left out of spend totals.
    llm_mode: str
    submitted_at: datetime
    # The graph's last state; None until the run finishes, so a case without one
    # is still running or crashed.
    final_state: dict[str, JsonValue] | None
    # The LangSmith root run, for a deep link; None when LangSmith is off.
    langsmith_run_id: str | None
