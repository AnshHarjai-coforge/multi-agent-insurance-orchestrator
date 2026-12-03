"""No prompt an agent sends holds a personal value of its case (ADR-0006).

The list of personal values is built here from the application and the records,
apart from the privacy module, so the test does not trust the code it checks.
"""

import pytest

from src.agents.enrichment import enrichment_agent
from src.agents.intake import intake_agent
from src.agents.recommendation import recommendation_agent
from src.agents.risk_scoring import risk_scoring_agent
from src.llm.fake import FakeLLMClient, load_offline_answers
from src.schemas.common import AgentName
from src.schemas.intake import Processability
from tests.helpers import (
    SYNTHETIC_DIR,
    PromptCapturingClient,
    load_agent_io,
    load_application_raw,
    load_scenarios,
    make_policy,
    make_source_store,
)

APPLICANT_FIELDS = [
    "first_name",
    "last_name",
    "date_of_birth",
    "license_number",
]
ADDRESS_FIELDS = ["street", "city", "zip"]
VEHICLE_FIELDS = ["vin", "garaging_zip"]
RECORD_FIELDS = ["license_number", "date_of_birth", "vin", "registered_zip", "zip"]
CLAIM_FIELDS = ["claim_number", "vin"]


def _add_fields(values, document, fields):
    """Add the text value of each listed field the document has."""
    for field in fields:
        if field in document and isinstance(document[field], str):
            values.append(document[field])


def _application_values(raw):
    """Return the personal values in an application."""
    values = []
    applicant = raw["applicant"]
    _add_fields(values, applicant, APPLICANT_FIELDS)
    if "address" in applicant and applicant["address"] is not None:
        _add_fields(values, applicant["address"], ADDRESS_FIELDS)
    _add_fields(values, raw["vehicle"], VEHICLE_FIELDS)
    return values


def _record_values(snapshots):
    """Return the personal values in the records copied into a case."""
    values = []
    for record_id in snapshots:
        record = snapshots[record_id]
        _add_fields(values, record, RECORD_FIELDS)
        if "claims" in record:
            for claim in record["claims"]:
                _add_fields(values, claim, CLAIM_FIELDS)
    return values


def _leaked(values, prompt):
    """Return each value that appears in the prompt, ignoring case."""
    leaked = []
    for value in values:
        if value.lower() in prompt.lower():
            leaked.append(value)
    return leaked


def _processable_scenarios():
    """Return the scenarios whose case goes on past Intake."""
    scenarios = []
    for scenario in load_scenarios():
        if scenario.expected.processability != Processability.NONE:
            scenarios.append(scenario)
    return scenarios


def _scenario_ids(scenarios):
    """Return the scenario IDs, for naming parametrized test cases."""
    ids = []
    for scenario in scenarios:
        ids.append(scenario.scenario_id)
    return ids


def _offline(scenario):
    """Return a fake client loaded with the scenario's offline answers."""
    return FakeLLMClient(load_offline_answers(SYNTHETIC_DIR, scenario.scenario_id))


def _raw(scenario):
    """Return the application a scenario runs."""
    return load_application_raw(scenario.application_file.removesuffix(".json"))


SCENARIOS = _processable_scenarios()
IDS = _scenario_ids(SCENARIOS)


@pytest.mark.parametrize("scenario", SCENARIOS, ids=IDS)
def test_intake_prompt_holds_no_personal_value(scenario):
    raw = _raw(scenario)
    llm = PromptCapturingClient(_offline(scenario))
    intake_agent(raw, make_policy(), llm, "claude-sonnet-5", "low")

    leaked = _leaked(_application_values(raw), llm.user_prompts[0])

    assert leaked == []


@pytest.mark.parametrize("scenario", SCENARIOS, ids=IDS)
def test_enrichment_prompt_holds_no_personal_value(scenario):
    raw = _raw(scenario)
    policy = make_policy()
    intake = intake_agent(raw, policy, _offline(scenario), "claude-sonnet-5", "low")
    llm = PromptCapturingClient(_offline(scenario))
    result = enrichment_agent(
        raw, intake, make_source_store(), policy, llm, "claude-sonnet-5", "low"
    )
    values = _application_values(raw) + _record_values(result.source_snapshots)

    leaked = _leaked(values, llm.user_prompts[0])

    assert leaked == []


@pytest.mark.parametrize("scenario", SCENARIOS, ids=IDS)
def test_risk_scoring_prompt_holds_no_personal_value(scenario):
    raw = _raw(scenario)
    policy = make_policy()
    sources = make_source_store()
    intake = intake_agent(raw, policy, _offline(scenario), "claude-sonnet-5", "low")
    enrichment = enrichment_agent(
        raw, intake, sources, policy, _offline(scenario), "claude-sonnet-5", "low"
    )
    llm = PromptCapturingClient(_offline(scenario))
    risk_scoring_agent(
        raw, intake, enrichment, sources, policy, llm, "claude-sonnet-5", "medium"
    )
    values = _application_values(raw) + _record_values(enrichment.source_snapshots)

    leaked = _leaked(values, llm.user_prompts[0])

    assert leaked == []


@pytest.mark.parametrize("scenario", SCENARIOS, ids=IDS)
def test_recommendation_prompt_holds_no_personal_value(scenario):
    raw = _raw(scenario)
    policy = make_policy()
    sources = make_source_store()
    intake = intake_agent(raw, policy, _offline(scenario), "claude-sonnet-5", "low")
    enrichment = enrichment_agent(
        raw, intake, sources, policy, _offline(scenario), "claude-sonnet-5", "low"
    )
    risk = risk_scoring_agent(
        raw,
        intake,
        enrichment,
        sources,
        policy,
        _offline(scenario),
        "claude-sonnet-5",
        "medium",
    )
    llm = PromptCapturingClient(_offline(scenario))
    recommendation_agent(
        raw, intake, enrichment, risk, sources, policy, llm, "claude-opus-5", "medium"
    )
    values = _application_values(raw) + _record_values(enrichment.source_snapshots)

    leaked = _leaked(values, llm.user_prompts[0])

    assert leaked == []


def test_intake_prompt_hides_accented_names_and_city_in_any_form():
    raw = load_application_raw("APP-1001")
    raw["applicant"]["first_name"] = "José"
    raw["applicant"]["last_name"] = "Núñez"
    raw["applicant"]["address"]["city"] = "San José"
    raw["applicant_statement"] = "José Núñez here. I drive around San José daily."
    answer = load_agent_io("intake", "no_findings")
    llm = PromptCapturingClient(FakeLLMClient({AgentName.INTAKE: answer}))
    intake_agent(raw, make_policy(), llm, "claude-sonnet-5", "low")
    # The plain text, the \u escapes that json.dumps writes by default, and the
    # pieces left over when only part of a name is replaced.
    values = ["José", "Núñez", "San José", "Jos\\u00e9", "N\\u00fa", "Jos", "Núñ"]

    leaked = _leaked(values, llm.user_prompts[0])

    assert leaked == []
