"""Run the pipeline on one application and print each agent's result and the decision.

Usage: uv run python scripts/run_case.py --scenario SCN-01 [--llm fake]
       uv run python scripts/run_case.py --file my_application.json --llm foundry
--llm fake replays the scenario's offline answers at no cost, so it needs
--scenario; --llm foundry calls Claude and costs money, and refuses to start once
measured live spend reaches MAX_BUDGET_USD. The default comes from LLM_MODE.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import NoReturn

from pydantic import JsonValue

from src.config import Settings, load_settings
from src.evidence.dataset import load_scenario_application
from src.llm.errors import NonRetryableError, RetryableError
from src.rules.policy import PolicyError
from src.schemas.case import CaseRecord, Escalation, SystemDecision
from src.schemas.enrichment import EnrichmentResult
from src.schemas.intake import IntakeResult
from src.schemas.recommendation import Recommendation
from src.schemas.risk import RiskAssessment
from src.service.build import build_components, build_llm, start_logging, utc_now
from src.service.case_service import (
    SpendingCapError,
    submit_case,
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
    """Print one line per agent: what it produced, or that it did not run."""
    intake = IntakeResult.model_validate(final_state["intake"])
    print(
        f"intake: {intake.processability} facts={len(intake.facts)} "
        f"issues={len(intake.issues)}"
    )
    if final_state["enrichment"] == {}:
        # Each later agent is skipped too, because the case escalated.
        print("enrichment, risk_scoring, recommendation: skipped")
        return
    enrichment = EnrichmentResult.model_validate(final_state["enrichment"])
    print(
        f"enrichment: lookups={len(enrichment.lookups)} "
        f"conflicts={len(enrichment.conflicts)} "
        f"data_gaps={len(enrichment.data_gaps)} "
        f"findings={len(enrichment.findings)}"
    )
    risk = RiskAssessment.model_validate(final_state["risk_scoring"])
    print(
        f"risk_scoring: score={risk.score} band={risk.band} "
        f"factors={len(risk.factors)} knockouts={len(risk.knockouts)} "
        f"considerations={len(risk.considerations)}"
    )
    recommendation = Recommendation.model_validate(final_state["recommendation"])
    print(
        f"recommendation: {recommendation.outcome} "
        f"(model proposed {recommendation.llm_proposed_outcome}) "
        f"allowed={'/'.join(recommendation.allowed_outcomes)} "
        f"citations={len(recommendation.cited_evidence)} "
        f"{recommendation.cited_evidence_status}"
    )


def print_summary(record: CaseRecord) -> None:
    """Print what each agent produced, the decision, and how to see the trace."""
    print(f"case {record.case_id} ({record.scenario_id}, llm={record.llm_mode})")
    if record.final_state is None:
        fail("the case has no final state")
    print_agents(record.final_state)
    if record.final_state["escalation"] != {}:
        escalation = Escalation.model_validate(record.final_state["escalation"])
        print(f"escalated: {escalation.reason_code}")
    decision = SystemDecision.model_validate(record.final_state["system_decision"])
    print(
        f"decision: {decision.outcome} ({', '.join(decision.reason_codes)}) "
        f"policy {decision.policy_version}"
    )
    print(f"trace: uv run python scripts/show_trace.py {record.case_id}")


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
        components = build_components(settings)
        llm = build_llm(settings, args.scenario, None)
    except (ValueError, OSError, PolicyError) as error:
        fail(f"settings problem: {error}")
    try:
        record = submit_case(
            application, args.scenario, llm, components, settings, utc_now
        )
    except SpendingCapError as error:
        fail(str(error))
    except (ValueError, RetryableError, NonRetryableError) as error:
        # The failed attempt is in the trace; the log lines above name the case.
        fail(f"the case stopped: {error}")
    print_summary(record)


if __name__ == "__main__":
    main()
