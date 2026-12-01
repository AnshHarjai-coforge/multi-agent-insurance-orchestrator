import pytest
from pydantic import ValidationError

from src.schemas.common import Fact
from src.schemas.evidence import EvidenceRef, EvidenceStatus
from tests.helpers import make_evidence_ref

pytestmark = pytest.mark.unit


def test_evidence_ref_quote_is_optional():
    ref = make_evidence_ref()

    assert ref.quote is None


def test_evidence_ref_keeps_a_quote_from_free_text():
    ref = EvidenceRef(
        source_id="APP-1011",
        field_path="/applicant_statement",
        quote="I drive for a rideshare app",
    )

    assert ref.quote == "I drive for a rideshare app"


def test_fact_rejects_unknown_evidence_status():
    with pytest.raises(ValidationError):
        Fact(
            fact_id="F-001",
            name="driver_age",
            value=35,
            evidence=[make_evidence_ref()],
            evidence_status="PROBABLY",
        )


def test_fact_survives_json_round_trip():
    fact = Fact(
        fact_id="R-003",
        name="at_fault_accidents",
        value=1,
        evidence=[make_evidence_ref()],
        evidence_status=EvidenceStatus.VERIFIED,
    )

    reloaded = Fact.model_validate(fact.model_dump(mode="json"))

    assert reloaded == fact
