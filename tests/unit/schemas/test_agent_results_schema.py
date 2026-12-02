"""Agent results travel between agents as plain JSON (ADR-0001), so each must survive
being dumped to JSON and loaded back unchanged."""

import pytest
from pydantic import ValidationError

from src.schemas.enrichment import EnrichmentResult
from src.schemas.intake import IntakeResult
from src.schemas.recommendation import Recommendation
from src.schemas.risk import RiskAssessment
from tests.helpers import (
    make_enrichment_result,
    make_intake_result,
    make_recommendation,
    make_risk_assessment,
)

pytestmark = pytest.mark.unit


def test_intake_result_survives_json_round_trip():
    result = make_intake_result()

    reloaded = IntakeResult.model_validate(result.model_dump(mode="json"))

    assert reloaded == result


def test_enrichment_result_survives_json_round_trip():
    result = make_enrichment_result()

    reloaded = EnrichmentResult.model_validate(result.model_dump(mode="json"))

    assert reloaded == result


def test_risk_assessment_survives_json_round_trip():
    result = make_risk_assessment()

    reloaded = RiskAssessment.model_validate(result.model_dump(mode="json"))

    assert reloaded == result


def test_recommendation_survives_json_round_trip():
    result = make_recommendation()

    reloaded = Recommendation.model_validate(result.model_dump(mode="json"))

    assert reloaded == result


def test_recommendation_rejects_unknown_outcome():
    data = make_recommendation().model_dump(mode="json")
    data["outcome"] = "MAYBE"

    with pytest.raises(ValidationError):
        Recommendation.model_validate(data)


def test_risk_assessment_requires_a_score():
    data = make_risk_assessment().model_dump(mode="json")
    del data["score"]

    with pytest.raises(ValidationError):
        RiskAssessment.model_validate(data)
