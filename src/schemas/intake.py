"""What the Intake agent produces (PRD F.1).

Only the parts Python produces are here. The parts the LLM adds (facts read from
the applicant's statement, clarification questions, a summary) come in Phase 4.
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


class IntakeResult(BaseModel):
    """What Intake hands on: the cleaned application, its facts and its problems."""

    # None when nothing in the application was usable.
    application: NormalizedApplication | None
    processability: Processability
    facts: list[Fact]
    issues: list[Issue]
