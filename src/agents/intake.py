"""The Intake agent (PRD F.1): the Python checks, then one LLM read of the statement.

The LLM's answer is only a proposal. Every quote is checked against the statement
and every field path against the application before an item is accepted; the
rest is recorded in rejected_llm_items with the reason.
"""

import json

from pydantic import JsonValue

from src.agents.privacy import ask_privately
from src.agents.prompts import INTAKE_SYSTEM_PROMPT
from src.config import Effort
from src.evidence.validator import normalize_text, read_pointer
from src.llm.client import LLMClient
from src.rules.facts import add_fact
from src.rules.intake_rules import run_intake_rules
from src.rules.policy import UnderwritingPolicy
from src.rules.validation import add_issue
from src.schemas.application import NormalizedApplication
from src.schemas.common import AgentName, Fact, Issue, IssueSeverity, IssueType
from src.schemas.evidence import EvidenceRef
from src.schemas.intake import (
    IntakeInterpretation,
    IntakeResult,
    InterpretedFact,
    StatementIssue,
    StatementIssueType,
)

STATEMENT_PATH = "/applicant_statement"


def intake_agent(
    raw_application: dict[str, JsonValue],
    policy: UnderwritingPolicy,
    llm: LLMClient,
    deployment: str,
    effort: Effort,
) -> IntakeResult:
    """Check and tidy an application, then have the LLM read the applicant's statement.

    The LLM is skipped, at no cost, when the application is unprocessable or has
    no statement.

    Args:
        raw_application: the application as submitted.
        policy: the underwriting policy.
        llm: the client to ask; the agent sees only the LLMClient interface.
        deployment: the Foundry deployment to call; the caller picks it, because
            the last retry uses the other model (ADR-0005).
        effort: how hard the model should think.

    Raises:
        RetryableError: passed on from the LLM call, so the caller can retry.
        NonRetryableError: passed on from the LLM call, or "privacy" when a
            personal value could not be hidden from the model.
    """
    result = run_intake_rules(raw_application, policy)
    application = result.application
    # Intake gives no application exactly when the case is unprocessable (NONE).
    if application is None:
        return skip_llm(result, "the application is unprocessable")
    statement = application.applicant_statement
    if statement is None:
        return skip_llm(result, "the statement is empty")
    # Personal values in the prompt are swapped for labels before the call and
    # back after it, so the model never sees them (ADR-0006).
    documents: list[JsonValue] = [raw_application]
    interpretation = ask_privately(
        llm,
        AgentName.INTAKE,
        deployment,
        effort,
        INTAKE_SYSTEM_PROMPT,
        build_user_prompt(application),
        IntakeInterpretation,
        documents,
    )
    return accept_interpretation(result, raw_application, statement, interpretation)


def skip_llm(result: IntakeResult, reason: str) -> IntakeResult:
    """Return the Python result unchanged, saying why the LLM step did not run."""
    return IntakeResult(
        application=result.application,
        processability=result.processability,
        facts=result.facts,
        issues=result.issues,
        clarification_questions=[],
        rejected_llm_items=[],
        summary=None,
        llm_skipped_reason=reason,
    )


def form_fields(application: NormalizedApplication) -> dict[str, JsonValue]:
    """Return the form answers the LLM needs, laid out the way the application is.

    The layout matches the application, so a field the LLM names is a real path.
    Names, date of birth, license number, street and VIN are left out, because
    reading the statement does not need them. Any personal value that is shown,
    such as the city, is swapped for a label before the call (ADR-0006).
    """
    applicant = application.applicant
    licensed = None
    if applicant.date_first_licensed is not None:
        licensed = applicant.date_first_licensed.isoformat()
    address = None
    if applicant.address is not None:
        address = applicant.address.model_dump(mode="json", exclude={"street"})
    prior_insurance = None
    if application.prior_insurance is not None:
        prior_insurance = application.prior_insurance.model_dump(mode="json")
    disclosures = None
    if application.disclosures is not None:
        disclosures = application.disclosures.model_dump(mode="json")
    vehicle = application.vehicle.model_dump(mode="json", exclude={"vin"})
    return {
        "applicant": {
            "license_state": applicant.license_state,
            "date_first_licensed": licensed,
            "address": address,
        },
        "vehicle": vehicle,
        "prior_insurance": prior_insurance,
        "disclosures": disclosures,
    }


def build_user_prompt(application: NormalizedApplication) -> str:
    """Build the user message: the form answers, two derived values, the statement.

    Both the answers and the statement come from the applicant, so both are wrapped
    in tags that the system prompt calls untrusted data.
    """
    # ensure_ascii=False keeps letters such as "é" as they are. The default writes
    # "\u00e9", which the privacy layer would not recognise as part of a name.
    fields = json.dumps(form_fields(application), indent=2, ensure_ascii=False)
    age = "unknown"
    if application.driver_age is not None:
        age = str(application.driver_age)
    years = "unknown"
    if application.years_licensed is not None:
        years = str(application.years_licensed)
    return (
        f"<application_fields>\n{fields}\n</application_fields>\n\n"
        f"Driver age at submission: {age}\n"
        f"Years licensed at submission: {years}\n\n"
        f"<applicant_statement>\n{application.applicant_statement}\n"
        "</applicant_statement>"
    )


def accept_interpretation(
    result: IntakeResult,
    raw_application: dict[str, JsonValue],
    statement: str,
    interpretation: IntakeInterpretation,
) -> IntakeResult:
    """Add the LLM items that pass their checks to the Python result.

    The rule facts and issues are copied, never changed, so a form answer always
    wins over anything the LLM read: the LLM can only add.
    """
    application_id = str(raw_application["application_id"])
    facts = list(result.facts)
    issues = list(result.issues)
    rejected: list[str] = []
    for fact in interpretation.facts:
        add_interpreted_fact(facts, rejected, application_id, statement, fact)
    for issue in interpretation.issues:
        add_statement_issue(issues, rejected, raw_application, statement, issue)
    return IntakeResult(
        application=result.application,
        processability=result.processability,
        facts=facts,
        issues=issues,
        clarification_questions=interpretation.clarification_questions,
        rejected_llm_items=rejected,
        summary=interpretation.summary,
        llm_skipped_reason=None,
    )


def quote_problem(quote: str, statement: str) -> str | None:
    """Say what is wrong with a quote, or None if it appears in the statement.

    Case and spacing are ignored, the same way the evidence validator compares.
    """
    wanted = normalize_text(quote)
    # An empty quote would be "found" in any statement, so it proves nothing.
    if wanted == "":
        return "the quote is empty"
    if wanted not in normalize_text(statement):
        return "the quote is not in the statement"
    return None


def field_path_problem(
    raw_application: dict[str, JsonValue], field_path: str
) -> str | None:
    """Say what is wrong with a field path, or None if it names one form answer.

    A path to a whole section, such as "/disclosures", is refused: an issue must
    point at the one answer it disagrees with.
    """
    # The empty pointer means the whole application, which is not one field.
    if field_path == "":
        return "the field path is empty"
    try:
        value = read_pointer(raw_application, field_path)
    except KeyError:
        return f"unknown field {field_path}"
    if isinstance(value, dict) or isinstance(value, list):
        return f"{field_path} is a whole section, not one field"
    return None


def has_fact_named(facts: list[Fact], name: str) -> bool:
    """Tell whether a fact with this name is already in the list."""
    for fact in facts:
        if fact.name == name:
            return True
    return False


def add_interpreted_fact(
    facts: list[Fact],
    rejected: list[str],
    application_id: str,
    statement: str,
    fact: InterpretedFact,
) -> None:
    """Add one LLM fact if its quote is real and its name is new; else record why not.

    One fact per name keeps the facts easy to read by name, as scoring does.
    """
    name = fact.name.value
    problem = quote_problem(fact.quote, statement)
    if problem is None and has_fact_named(facts, name):
        problem = "a fact with this name was already accepted"
    if problem is not None:
        rejected.append(f"fact {name}: {problem}")
        return
    evidence = [
        EvidenceRef(
            source_id=application_id, field_path=STATEMENT_PATH, quote=fact.quote
        )
    ]
    add_fact(facts, "F", name, True, evidence)


def add_statement_issue(
    issues: list[Issue],
    rejected: list[str],
    raw_application: dict[str, JsonValue],
    statement: str,
    issue: StatementIssue,
) -> None:
    """Add one LLM issue if its quote and field are real; else record why not.

    Python sets the severity: MEDIUM for an inconsistency, LOW for an ambiguity.
    Neither fires a gate; they are there for the human reviewer.
    """
    problem = quote_problem(issue.quote, statement)
    if problem is None and issue.field_path is not None:
        problem = field_path_problem(raw_application, issue.field_path)
    if problem is not None:
        label = f'{issue.issue_type.value} issue "{issue.message}"'
        rejected.append(f"{label}: {problem}")
        return
    application_id = str(raw_application["application_id"])
    evidence = [
        EvidenceRef(
            source_id=application_id, field_path=STATEMENT_PATH, quote=issue.quote
        )
    ]
    field_path = STATEMENT_PATH
    if issue.field_path is not None:
        field_path = issue.field_path
        evidence.append(EvidenceRef(source_id=application_id, field_path=field_path))
    issue_type = IssueType.AMBIGUOUS
    severity = IssueSeverity.LOW
    if issue.issue_type == StatementIssueType.INCONSISTENT:
        issue_type = IssueType.INCONSISTENT
        severity = IssueSeverity.MEDIUM
    add_issue(issues, issue_type, severity, field_path, issue.message, evidence)
