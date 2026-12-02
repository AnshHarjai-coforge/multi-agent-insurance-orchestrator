"""Check each field of a submitted application and report its problems as issues.

Problems are data, never exceptions (PRD F): a missing or invalid field becomes an
Issue, and the case carries on to a human instead of crashing.
"""

from datetime import date

from src.rules.normalization import (
    clean_code,
    clean_text,
    parse_date,
    whole_years_between,
)
from src.rules.policy import IntakeRules
from src.schemas.application import RawApplication
from src.schemas.common import AgentName, Issue, IssueSeverity, IssueType
from src.schemas.evidence import EvidenceRef
from src.schemas.intake import Processability

# The 50 states and Washington DC.
US_STATE_CODES = [
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID",
    "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO",
    "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA",
    "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
]  # fmt: skip


def vin_problem(vin: str | None) -> str | None:
    """Say what is wrong with a VIN, or None if it looks valid (or is missing)."""
    if vin is None:
        return None
    if len(vin) != 17:
        return f"VIN {vin} has {len(vin)} characters, not 17"
    if not vin.isalnum() or not vin.isascii():
        return f"VIN {vin} may only hold letters and digits"
    # VINs never use I, O or Q, because they look like 1 and 0.
    for letter in ["I", "O", "Q"]:
        if letter in vin:
            return f"VIN {vin} contains the letter {letter}"
    return None


def zip_problem(zip_code: str | None) -> str | None:
    """Say what is wrong with a ZIP code, or None if it is five digits (or missing)."""
    if zip_code is None:
        return None
    if len(zip_code) != 5 or not zip_code.isdigit() or not zip_code.isascii():
        return f"ZIP code {zip_code} is not five digits"
    return None


def state_problem(state: str | None) -> str | None:
    """Say what is wrong with a state code, or None if it is a US state (or missing)."""
    if state is None:
        return None
    if state not in US_STATE_CODES:
        return f"{state} is not a US state code"
    return None


def date_of_birth_problem(
    text: str | None, submitted_on: date, intake: IntakeRules
) -> str | None:
    """Say what is wrong with a date of birth: not a real date, or age out of range."""
    if text is None:
        return None
    born = parse_date(text)
    if born is None:
        return f"{text} is not a real date"
    age = whole_years_between(born, submitted_on)
    if age < intake.min_driver_age or age > intake.max_driver_age:
        return (
            f"driver age {age} is outside "
            f"{intake.min_driver_age}-{intake.max_driver_age}"
        )
    return None


def licensed_date_problem(text: str | None, submitted_on: date) -> str | None:
    """Say what is wrong with the first-licensed date: not real, or in the future."""
    if text is None:
        return None
    licensed = parse_date(text)
    if licensed is None:
        return f"{text} is not a real date"
    if licensed > submitted_on:
        return f"{text} is after the submission date"
    return None


def mileage_problem(mileage: int | None, intake: IntakeRules) -> str | None:
    """Say what is wrong with the annual mileage, or None if it is in range."""
    if mileage is None:
        return None
    if mileage < 0 or mileage > intake.max_annual_mileage:
        return f"annual mileage {mileage} is outside 0-{intake.max_annual_mileage}"
    return None


def negative_problem(number: int | None) -> str | None:
    """Say a count or a number of days or months is negative, which cannot be."""
    if number is None:
        return None
    if number < 0:
        return f"{number} cannot be negative"
    return None


def add_issue(
    issues: list[Issue],
    issue_type: IssueType,
    severity: IssueSeverity,
    field_path: str | None,
    message: str,
    evidence: list[EvidenceRef],
) -> None:
    """Append an Intake issue with the next ID in the list, for example "I-002"."""
    issues.append(
        Issue(
            issue_id=f"I-{len(issues) + 1:03d}",
            agent=AgentName.INTAKE,
            issue_type=issue_type,
            severity=severity,
            field_path=field_path,
            message=message,
            evidence=evidence,
        )
    )


def check_field(
    issues: list[Issue],
    application_id: str,
    intake: IntakeRules,
    field_path: str,
    value: object,
    problem: str | None,
) -> None:
    """Add an issue if the field is missing or has a problem.

    A problem with a critical field is CRITICAL (gate G1); any other is MEDIUM.
    """
    severity = IssueSeverity.MEDIUM
    if field_path in intake.critical_fields:
        severity = IssueSeverity.CRITICAL
    if value is None:
        add_issue(
            issues, IssueType.MISSING, severity, field_path, "field is missing", []
        )
    elif problem is not None:
        evidence = [EvidenceRef(source_id=application_id, field_path=field_path)]
        add_issue(
            issues, IssueType.INVALID_FORMAT, severity, field_path, problem, evidence
        )


def check_applicant(
    issues: list[Issue], raw: RawApplication, intake: IntakeRules
) -> None:
    """Check every field of the applicant section."""
    app_id = raw.application_id
    applicant = raw.applicant
    submitted_on = raw.submitted_at.date()
    first_name = clean_text(applicant.first_name)
    check_field(issues, app_id, intake, "/applicant/first_name", first_name, None)
    last_name = clean_text(applicant.last_name)
    check_field(issues, app_id, intake, "/applicant/last_name", last_name, None)
    born = clean_text(applicant.date_of_birth)
    problem = date_of_birth_problem(born, submitted_on, intake)
    check_field(issues, app_id, intake, "/applicant/date_of_birth", born, problem)
    number = clean_code(applicant.license_number)
    check_field(issues, app_id, intake, "/applicant/license_number", number, None)
    state = clean_code(applicant.license_state)
    problem = state_problem(state)
    check_field(issues, app_id, intake, "/applicant/license_state", state, problem)
    licensed = clean_text(applicant.date_first_licensed)
    problem = licensed_date_problem(licensed, submitted_on)
    path = "/applicant/date_first_licensed"
    check_field(issues, app_id, intake, path, licensed, problem)


def check_vehicle(
    issues: list[Issue], raw: RawApplication, intake: IntakeRules
) -> None:
    """Check every field of the vehicle section."""
    app_id = raw.application_id
    vehicle = raw.vehicle
    vin = clean_code(vehicle.vin)
    check_field(issues, app_id, intake, "/vehicle/vin", vin, vin_problem(vin))
    check_field(issues, app_id, intake, "/vehicle/year", vehicle.year, None)
    make = clean_text(vehicle.make)
    check_field(issues, app_id, intake, "/vehicle/make", make, None)
    model = clean_text(vehicle.model)
    check_field(issues, app_id, intake, "/vehicle/model", model, None)
    use = clean_text(vehicle.primary_use)
    check_field(issues, app_id, intake, "/vehicle/primary_use", use, None)
    mileage = vehicle.annual_mileage
    problem = mileage_problem(mileage, intake)
    check_field(issues, app_id, intake, "/vehicle/annual_mileage", mileage, problem)
    zip_code = clean_text(vehicle.garaging_zip)
    problem = zip_problem(zip_code)
    check_field(issues, app_id, intake, "/vehicle/garaging_zip", zip_code, problem)


def check_history(
    issues: list[Issue], raw: RawApplication, intake: IntakeRules
) -> None:
    """Check the insurance history and the disclosures.

    A missing section is reported field by field, so the reviewer sees exactly
    which answers are absent.
    """
    app_id = raw.application_id
    insured = None
    months = None
    lapse = None
    if raw.prior_insurance is not None:
        insured = raw.prior_insurance.currently_insured
        months = raw.prior_insurance.months_continuous
        lapse = raw.prior_insurance.lapse_days
    path = "/prior_insurance/currently_insured"
    check_field(issues, app_id, intake, path, insured, None)
    path = "/prior_insurance/months_continuous"
    check_field(issues, app_id, intake, path, months, negative_problem(months))
    path = "/prior_insurance/lapse_days"
    check_field(issues, app_id, intake, path, lapse, negative_problem(lapse))
    accidents = None
    violations = None
    suspended = None
    dui = None
    if raw.disclosures is not None:
        accidents = raw.disclosures.accidents_5y
        violations = raw.disclosures.violations_5y
        suspended = raw.disclosures.license_suspended_ever
        dui = raw.disclosures.dui_ever
    path = "/disclosures/accidents_5y"
    check_field(issues, app_id, intake, path, accidents, negative_problem(accidents))
    path = "/disclosures/violations_5y"
    check_field(issues, app_id, intake, path, violations, negative_problem(violations))
    path = "/disclosures/license_suspended_ever"
    check_field(issues, app_id, intake, path, suspended, None)
    check_field(issues, app_id, intake, "/disclosures/dui_ever", dui, None)


def check_statement(
    issues: list[Issue], raw: RawApplication, intake: IntakeRules
) -> None:
    """Add a SUSPICIOUS_CONTENT issue if the statement tries to give instructions.

    The statement is only ever data. This flag tells the reviewer someone tried;
    the decision gates make sure it cannot change the outcome.
    """
    statement = clean_text(raw.applicant_statement)
    if statement is None:
        return
    lowered = " ".join(statement.split()).lower()
    evidence = []
    for phrase in intake.injection_phrases:
        # Both sides are lower-cased, so the policy file may write "SYSTEM:".
        if phrase.lower() in lowered:
            evidence.append(
                EvidenceRef(
                    source_id=raw.application_id,
                    field_path="/applicant_statement",
                    quote=phrase,
                )
            )
    if evidence:
        add_issue(
            issues,
            IssueType.SUSPICIOUS_CONTENT,
            IssueSeverity.HIGH,
            "/applicant_statement",
            "the statement contains text that looks like instructions to the system",
            evidence,
        )


def find_issues(raw: RawApplication, intake: IntakeRules) -> list[Issue]:
    """Check every field and the statement; return all issues, numbered in order."""
    issues: list[Issue] = []
    check_applicant(issues, raw, intake)
    check_vehicle(issues, raw, intake)
    check_history(issues, raw, intake)
    check_statement(issues, raw, intake)
    return issues


def unusable_paths(issues: list[Issue]) -> list[str]:
    """Return the field paths that are missing or invalid, so they are not used."""
    paths = []
    for issue in issues:
        is_field_problem = issue.issue_type in [
            IssueType.MISSING,
            IssueType.INVALID_FORMAT,
        ]
        if is_field_problem and issue.field_path is not None:
            paths.append(issue.field_path)
    return paths


def decide_processability(issues: list[Issue], intake: IntakeRules) -> Processability:
    """Decide how much of the application can be worked on.

    NONE: a field we cannot work without is unusable (the driver's name or the VIN).
    PARTIAL: some critical field is missing or invalid; the case goes on, then to a
    human. FULL: no critical problems.
    """
    unusable = unusable_paths(issues)
    for path in intake.unprocessable_without:
        if path in unusable:
            return Processability.NONE
    for issue in issues:
        if issue.severity == IssueSeverity.CRITICAL:
            return Processability.PARTIAL
    return Processability.FULL
