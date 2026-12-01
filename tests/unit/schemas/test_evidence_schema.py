import pytest

from src.schemas.evidence import RefStatus, VerifiedEvidence
from src.schemas.sources import SourceType
from tests.helpers import make_evidence_ref

pytestmark = pytest.mark.unit


def test_evidence_ref_quote_is_optional():
    ref = make_evidence_ref()

    assert ref.quote is None


def test_verified_evidence_allows_no_source_type_for_unknown_source():
    evidence = VerifiedEvidence(
        ref=make_evidence_ref(),
        source_type=None,
        status=RefStatus.UNKNOWN_SOURCE,
        resolved_value=None,
    )

    assert evidence.status == RefStatus.UNKNOWN_SOURCE


def test_verified_evidence_survives_json_round_trip():
    evidence = VerifiedEvidence(
        ref=make_evidence_ref(),
        source_type=SourceType.CLAIMS,
        status=RefStatus.VALID,
        resolved_value="AF",
    )

    reloaded = VerifiedEvidence.model_validate(evidence.model_dump(mode="json"))

    assert reloaded == evidence
