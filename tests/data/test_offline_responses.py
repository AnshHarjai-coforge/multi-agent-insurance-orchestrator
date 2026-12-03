"""The offline LLM answers that `--llm fake` replays: one file per scenario, each
answer accepted by its agent with nothing rejected."""

import pytest

from src.agents.intake import intake_agent
from src.llm.fake import FakeLLMClient, load_offline_answers
from tests.helpers import (
    SYNTHETIC_DIR,
    find_fact,
    load_application_raw,
    load_scenarios,
    make_policy,
    scenario_ids,
)


def _run_intake_offline(scenario):
    """Run the intake agent on a scenario with its offline answers."""
    application_id = scenario.application_file.removesuffix(".json")
    answers = load_offline_answers(SYNTHETIC_DIR, scenario.scenario_id)
    llm = FakeLLMClient(answers)
    raw = load_application_raw(application_id)
    return intake_agent(raw, make_policy(), llm, "claude-sonnet-5", "low")


@pytest.mark.parametrize("scenario", load_scenarios(), ids=scenario_ids())
def test_offline_intake_answer_is_accepted_without_rejections(scenario):
    result = _run_intake_offline(scenario)

    rejected = result.rejected_llm_items

    assert rejected == []


def test_offline_intake_answer_for_scn_11_reports_commercial_use():
    # SCN-11 is referred by gate G7, which needs this fact from the statement.
    scenario = None
    for candidate in load_scenarios():
        if candidate.scenario_id == "SCN-11":
            scenario = candidate

    result = _run_intake_offline(scenario)

    assert find_fact(result.facts, "commercial_use_indicated").value is True
