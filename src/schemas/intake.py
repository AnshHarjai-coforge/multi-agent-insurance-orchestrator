"""What the Intake agent produces (PRD F.1), and what its LLM is asked to return.

IntakeInterpretation and its parts are the LLM's proposal. Python checks each item
before any of it reaches IntakeResult, the accepted output.
"""

from enum import StrEnum

from pydantic import BaseModel

from src.schemas.application import NormalizedApplication
from src.schemas.common import Fact, Issue


class Processability(StrEnum):
    """How much of the application can be worked on."""

    # Everything needed is present and valid.
    FULL = "FULL"
    # Some critical fields are missing or invalid; the case continues and is referred.
    PARTIAL = "PARTIAL"
    # Nothing usable; the case goes straight to a human.
    NONE = "NONE"


class InterpretedFactName(StrEnum):
    """The only facts the LLM may read from the applicant's statement.

    A closed list, so the model cannot invent new kinds of fact. Gate G7 reads
    commercial_use_indicated (policy [gates].out_of_appetite_facts).
    """

    # The car is used to earn money: rideshare, delivery, business errands.
    COMMERCIAL_USE_INDICATED = "commercial_use_indicated"
    # An accident or traffic violation that the disclosures do not show.
    UNDISCLOSED_INCIDENT_MENTIONED = "undisclosed_incident_mentioned"
    # Someone other than the applicant drives the car.
    ADDITIONAL_DRIVER_MENTIONED = "additional_driver_mentioned"
    # The car has been changed from how it left the factory.
    VEHICLE_MODIFICATION_MENTIONED = "vehicle_modification_mentioned"


class InterpretedFact(BaseModel):
    """A fact the LLM says the statement contains, with the words that show it.

    There is no value field: a fact that is reported is true, and Python sets the
    value when it accepts the fact.
    """

    name: InterpretedFactName
    # Must be copied word for word from the statement; Python checks it.
    quote: str


class StatementIssueType(StrEnum):
    """The two kinds of problem the LLM may report about the statement."""

    # The statement is vague where an underwriter needs a clear answer.
    AMBIGUOUS = "AMBIGUOUS"
    # The statement disagrees with an answer on the form.
    INCONSISTENT = "INCONSISTENT"


class StatementIssue(BaseModel):
    """A problem the LLM found in the statement. Python decides its severity."""

    issue_type: StatementIssueType
    message: str
    # Must be copied word for word from the statement; Python checks it.
    quote: str
    # The form field the statement disagrees with, as a JSON Pointer such as
    # "/disclosures/accidents_5y"; None when the issue is about no one field.
    field_path: str | None


class IntakeInterpretation(BaseModel):
    """Everything the intake LLM returns from one read of the statement."""

    facts: list[InterpretedFact]
    issues: list[StatementIssue]
    clarification_questions: list[str]
    # One neutral paragraph about what the statement says.
    summary: str


class IntakeResult(BaseModel):
    """What Intake hands on: the cleaned application, its facts and its problems.

    The last four fields come from the LLM step. They have defaults so that the
    Python half (run_intake_rules) can build a result before the LLM step runs;
    the agent always sets them. Pydantic copies a [] default for every new
    object, so results never share one list.
    """

    # None when nothing in the application was usable.
    application: NormalizedApplication | None
    processability: Processability
    facts: list[Fact]
    issues: list[Issue]
    clarification_questions: list[str] = []
    # One line per LLM item that failed a check, saying which item and why.
    rejected_llm_items: list[str] = []
    # None when the LLM step did not run.
    summary: str | None = None
    # Why the LLM step did not run; None when it ran.
    llm_skipped_reason: str | None = None
