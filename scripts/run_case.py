"""Run the pipeline on one application and print each agent's result and the decision.

Usage: uv run python scripts/run_case.py --scenario SCN-01 [--llm fake]
       uv run python scripts/run_case.py --file my_application.json --llm foundry
       uv run python scripts/run_case.py --scenario SCN-01 --fault risk_scoring:3
--llm fake replays the scenario's offline answers at no cost, so it needs
--scenario; --llm foundry calls Claude and costs money, and refuses to start once
measured live spend reaches MAX_BUDGET_USD. The default comes from LLM_MODE.
A scenario uses its own fault plan (SCN-07, SCN-08). --fault AGENT:TIMEOUTS makes
that agent's first calls time out instead, and --fault none turns faults off.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import NoReturn

from pydantic import JsonValue

from src.config import Settings, load_settings
from src.evidence.dataset import load_scenario_application
from src.rules.policy import PolicyError
from src.schemas.case import CaseRecord, Escalation, SystemDecision
from src.schemas.common import AgentName
from src.schemas.enrichment import EnrichmentResult
from src.schemas.intake import IntakeResult
from src.schemas.recommendation import Recommendation
from src.schemas.risk import RiskAssessment
from src.schemas.scenario import FaultPlan
from src.schemas.trace import TraceRow
from src.service.build import (
    build_components,
    build_llm,
    choose_fault_plan,
    start_logging,
    utc_now,
)
from src.service.case_service import (
    SpendingCapError,
    get_case_events,
    submit_case,
    trace_rows,
    validate_application_payload,
)


def fail(message: str) -> NoReturn:
    """Print a message for the person running the script and stop with exit code 1."""
    print(message)
    sys.exit(1)


def parse_args(default_llm: str) -> argparse.Namespace:
    """Read the command-line flags; the default LLM mode comes from Settings."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--scenario", help="for example SCN-01")
    source.add_argument("--file", type=Path, help="an application JSON file")
    parser.add_argument("--llm", choices=["fake", "foundry"], default=default_llm)
    parser.add_argument(
        "--fault",
        help="AGENT:TIMEOUTS such as risk_scoring:2, or none; "
        "replaces the scenario's own fault plan",
    )
    return parser.parse_args()


def load_application(settings: Settings, args: argparse.Namespace) -> dict:
    """Return the application from the scenario or the file the flags name."""
    if args.scenario is not None:
        try:
            return load_scenario_application(settings.synthetic_data_dir, args.scenario)
        except ValueError:
            fail(f"unknown scenario {args.scenario}; see data/synthetic/scenarios.json")
    try:
        application: dict[str, JsonValue] = json.loads(args.file.read_text())
    except json.JSONDecodeError as error:
        fail(f"{args.file} is not valid JSON: {error}")
    except OSError as error:
        # Covers a missing file, a folder and a file we may not read.
        fail(f"cannot read {args.file}: {error.strerror}")
    problems = validate_application_payload(application)
    if problems:
        fail(f"{args.file} is not a valid application:\n" + "\n".join(problems))
    return application


def print_agents(final_state: dict) -> None:
    """Print one line per agent: what it produced, or that it has no result."""
    for agent in AgentName:
        if final_state[agent] == {}:
            # The agent failed, or was skipped because the case escalated.
            print(f"{agent}: no result")
        else:
            print(agent_line(agent, final_state[agent]))


def agent_line(agent: AgentName, slot: dict) -> str:
    """Return one line describing what an agent produced."""
    if agent == AgentName.INTAKE:
        intake = IntakeResult.model_validate(slot)
        return (
            f"intake: {intake.processability} facts={len(intake.facts)} "
            f"issues={len(intake.issues)}"
        )
    if agent == AgentName.ENRICHMENT:
        enrichment = EnrichmentResult.model_validate(slot)
        return (
            f"enrichment: lookups={len(enrichment.lookups)} "
            f"conflicts={len(enrichment.conflicts)} "
            f"data_gaps={len(enrichment.data_gaps)} "
            f"findings={len(enrichment.findings)}"
        )
    if agent == AgentName.RISK_SCORING:
        risk = RiskAssessment.model_validate(slot)
        return (
            f"risk_scoring: score={risk.score} band={risk.band} "
            f"factors={len(risk.factors)} knockouts={len(risk.knockouts)} "
            f"considerations={len(risk.considerations)}"
        )
    recommendation = Recommendation.model_validate(slot)
    return (
        f"recommendation: {recommendation.outcome} "
        f"(model proposed {recommendation.llm_proposed_outcome}) "
        f"allowed={'/'.join(recommendation.allowed_outcomes)} "
        f"citations={len(recommendation.cited_evidence)} "
        f"{recommendation.cited_evidence_status}"
    )


def print_failed_agents_attempts(
    rows: list[TraceRow], max_attempts: int, failed_agent: str | None
) -> None:
    """Print every attempt of each agent that had a failed attempt, in order.

    failed_agent is the agent the case escalated on, or None. Its last attempt
    is marked "not retried" when it came before max_attempts, because the error
    (a refusal, a bad setting, a bug) was not worth another try.
    """
    agents_with_failures = []
    for row in rows:
        if row.status == "failed" and row.agent not in agents_with_failures:
            agents_with_failures.append(row.agent)
    for index in range(len(rows)):
        row = rows[index]
        if row.agent not in agents_with_failures or row.attempt is None:
            continue
        error = ""
        if row.error_type is not None:
            error = f" ({row.error_type})"
        line = (
            f"{row.agent} attempt {row.attempt}/{max_attempts}: "
            f"{row.status}{error} on {row.deployment}"
        )
        last_of_agent = index == len(rows) - 1 or rows[index + 1].agent != row.agent
        stopped_early = row.attempt < max_attempts and row.status == "failed"
        if row.agent == failed_agent and last_of_agent and stopped_early:
            line = f"{line}, not retried"
        print(line)


def print_escalation(escalation_slot: dict) -> None:
    """Print why the case escalated, and which agent failed if one did."""
    escalation = Escalation.model_validate(escalation_slot)
    line = f"escalated: {escalation.reason_code}"
    if escalation.failed_agent is not None:
        line = (
            f"{line} ({escalation.failed_agent} failed: {escalation.error_type}, "
            f"{escalation.attempts} attempts)"
        )
    print(line)


def print_summary(record: CaseRecord, rows: list[TraceRow], max_attempts: int) -> None:
    """Print what each agent produced, the decision, and how to see the trace."""
    print(f"case {record.case_id} ({record.scenario_id}, llm={record.llm_mode})")
    if record.final_state is None:
        fail("the case has no final state")
    print_agents(record.final_state)
    failed_agent = None
    if record.final_state["escalation"] != {}:
        failed_agent = record.final_state["escalation"]["failed_agent"]
    print_failed_agents_attempts(rows, max_attempts, failed_agent)
    if record.final_state["escalation"] != {}:
        print_escalation(record.final_state["escalation"])
    decision = SystemDecision.model_validate(record.final_state["system_decision"])
    print(
        f"decision: {decision.outcome} ({', '.join(decision.reason_codes)}) "
        f"policy {decision.policy_version}"
    )
    print(f"trace: uv run python scripts/show_trace.py {record.case_id}")


def describe_fault_plan(plan: FaultPlan | None) -> str:
    """Return one line saying which simulated timeouts the case will meet."""
    if plan is None or plan.timeouts == 0:
        return "fault plan: none"
    return f"fault plan: the first {plan.timeouts} {plan.agent} calls time out"


def main() -> None:
    """Run one case and print its summary."""
    try:
        settings = load_settings()
    except ValueError as error:
        # A typo in the env file, for example LLM_MODE=Fake, stops here.
        fail(f"settings problem: {error}")
    args = parse_args(settings.llm_mode)
    settings = settings.model_copy(update={"llm_mode": args.llm})
    start_logging(settings)
    application = load_application(settings, args)
    try:
        fault_plan = choose_fault_plan(
            settings.synthetic_data_dir, args.scenario, args.fault
        )
    except ValueError as error:
        fail(str(error))
    try:
        components = build_components(settings)
        llm = build_llm(settings, args.scenario, fault_plan)
    except (ValueError, OSError, PolicyError) as error:
        fail(f"settings problem: {error}")
    print(describe_fault_plan(fault_plan))
    try:
        record = submit_case(
            application, args.scenario, llm, components, settings, utc_now
        )
    except SpendingCapError as error:
        fail(str(error))
    except ValueError as error:
        fail(f"the case stopped: {error}")
    rows = trace_rows(get_case_events(components.store, record.case_id))
    print_summary(record, rows, settings.max_attempts)


if __name__ == "__main__":
    main()
