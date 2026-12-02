"""The Python half of the Intake agent (PRD F.1): check, tidy and turn into facts.

The Intake agent (Phase 4) calls run_intake_rules first, then adds what the LLM
reads from the applicant's statement.
"""

from pydantic import JsonValue, ValidationError

from src.rules.facts import add_fact
from src.rules.normalization import normalize_application
from src.rules.policy import HistoryRules, UnderwritingPolicy
from src.rules.validation import (
    add_issue,
    decide_processability,
    find_issues,
    unusable_paths,
)
from src.schemas.application import (
    NormalizedApplication,
    PriorInsurance,
    RawApplication,
)
from src.schemas.common import Fact, Issue, IssueSeverity, IssueType
from src.schemas.evidence import EvidenceRef
from src.schemas.intake import IntakeResult, Processability


def structure_issues(error: ValidationError) -> list[Issue]:
    """Turn a failed structure check into one CRITICAL issue per bad field.

    This is only a backstop. The case service rejects such a payload before a case
    exists (PRD FR-2), so in normal use Intake only sees well-formed applications.
    """
    issues: list[Issue] = []
    for detail in error.errors():
        path_parts = []
        for part in detail["loc"]:
            path_parts.append(str(part))
        field_path = "/" + "/".join(path_parts)
        issue_type = IssueType.INVALID_FORMAT
        if detail["type"] == "missing":
            issue_type = IssueType.MISSING
        add_issue(
            issues, issue_type, IssueSeverity.CRITICAL, field_path, detail["msg"], []
        )
    return issues


def add_field_fact(
    facts: list[Fact],
    application_id: str,
    name: str,
    value: JsonValue,
    field_path: str,
) -> None:
    """Add a fact that copies one application field; skip it if it is unusable."""
    if value is None:
        return
    evidence = [EvidenceRef(source_id=application_id, field_path=field_path)]
    add_fact(facts, "F", name, value, evidence)


def add_driver_facts(facts: list[Fact], application: NormalizedApplication) -> None:
    """Add the driver's age and years licensed, both worked out at submission."""
    app_id = application.application_id
    if application.driver_age is not None:
        evidence = [
            EvidenceRef(source_id=app_id, field_path="/applicant/date_of_birth"),
            EvidenceRef(source_id=app_id, field_path="/submitted_at"),
        ]
        add_fact(facts, "F", "driver_age", application.driver_age, evidence)
    if application.years_licensed is not None:
        evidence = [
            EvidenceRef(source_id=app_id, field_path="/applicant/date_first_licensed"),
            EvidenceRef(source_id=app_id, field_path="/submitted_at"),
        ]
        add_fact(facts, "F", "years_licensed", application.years_licensed, evidence)


def add_vehicle_facts(facts: list[Fact], application: NormalizedApplication) -> None:
    """Add the vehicle fields that scoring and the conflict checks use."""
    app_id = application.application_id
    vehicle = application.vehicle
    add_field_fact(facts, app_id, "vehicle_year", vehicle.year, "/vehicle/year")
    add_field_fact(facts, app_id, "vehicle_make", vehicle.make, "/vehicle/make")
    add_field_fact(facts, app_id, "vehicle_model", vehicle.model, "/vehicle/model")
    mileage = vehicle.annual_mileage
    add_field_fact(facts, app_id, "annual_mileage", mileage, "/vehicle/annual_mileage")
    zip_code = vehicle.garaging_zip
    add_field_fact(facts, app_id, "garaging_zip", zip_code, "/vehicle/garaging_zip")


def add_has_prior_insurance_fact(
    facts: list[Fact],
    application_id: str,
    prior: PriorInsurance,
    history: HistoryRules,
) -> None:
    """Add whether the applicant counts as insured before this application.

    It is false when the applicant is not insured now, whatever the gap says, or
    when the gap in cover is longer than the policy allows. When the answer cannot
    be told, no fact is added: scoring then lists it as a missing input, which
    sends the case to a human (gate G4).
    """
    insured_path = "/prior_insurance/currently_insured"
    insured_ref = EvidenceRef(source_id=application_id, field_path=insured_path)
    if prior.currently_insured is False:
        add_fact(facts, "F", "has_prior_insurance", False, [insured_ref])
        return
    if prior.currently_insured is None or prior.lapse_days is None:
        return
    lapse_path = "/prior_insurance/lapse_days"
    lapse_ref = EvidenceRef(source_id=application_id, field_path=lapse_path)
    has_prior = prior.lapse_days <= history.max_lapse_days
    add_fact(facts, "F", "has_prior_insurance", has_prior, [insured_ref, lapse_ref])


def add_insurance_facts(
    facts: list[Fact], application: NormalizedApplication, history: HistoryRules
) -> None:
    """Add how long the applicant has been insured, and if that counts as insured."""
    prior = application.prior_insurance
    if prior is None:
        return
    app_id = application.application_id
    months = prior.months_continuous
    path = "/prior_insurance/months_continuous"
    add_field_fact(facts, app_id, "months_continuous_coverage", months, path)
    add_has_prior_insurance_fact(facts, app_id, prior, history)


def add_disclosure_facts(facts: list[Fact], application: NormalizedApplication) -> None:
    """Add what the applicant disclosed; the conflict checks compare it with records."""
    disclosures = application.disclosures
    if disclosures is None:
        return
    app_id = application.application_id
    add_field_fact(
        facts,
        app_id,
        "disclosed_accidents_5y",
        disclosures.accidents_5y,
        "/disclosures/accidents_5y",
    )
    add_field_fact(
        facts,
        app_id,
        "disclosed_violations_5y",
        disclosures.violations_5y,
        "/disclosures/violations_5y",
    )
    add_field_fact(
        facts,
        app_id,
        "disclosed_license_suspended",
        disclosures.license_suspended_ever,
        "/disclosures/license_suspended_ever",
    )
    add_field_fact(
        facts, app_id, "disclosed_dui", disclosures.dui_ever, "/disclosures/dui_ever"
    )


def build_application_facts(
    application: NormalizedApplication, history: HistoryRules
) -> list[Fact]:
    """Build a fact for each application value that scoring, conflicts or gates use."""
    facts: list[Fact] = []
    add_driver_facts(facts, application)
    add_vehicle_facts(facts, application)
    add_insurance_facts(facts, application, history)
    add_disclosure_facts(facts, application)
    return facts


def run_intake_rules(
    raw_application: dict[str, JsonValue], policy: UnderwritingPolicy
) -> IntakeResult:
    """Check, tidy and turn a submitted application into facts and issues.

    An application whose structure is broken, or that lacks a field we cannot work
    without, is NONE: it has no normalized application and no facts.
    """
    try:
        raw = RawApplication.model_validate(raw_application)
    except ValidationError as error:
        return IntakeResult(
            application=None,
            processability=Processability.NONE,
            facts=[],
            issues=structure_issues(error),
        )
    issues = find_issues(raw, policy.intake)
    processability = decide_processability(issues, policy.intake)
    if processability == Processability.NONE:
        return IntakeResult(
            application=None, processability=processability, facts=[], issues=issues
        )
    application = normalize_application(raw, unusable_paths(issues))
    return IntakeResult(
        application=application,
        processability=processability,
        facts=build_application_facts(application, policy.history),
        issues=issues,
    )
