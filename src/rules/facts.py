"""Build facts with stable, numbered IDs. Used by both Intake and Enrichment rules."""

from pydantic import JsonValue

from src.schemas.common import Fact
from src.schemas.evidence import EvidenceRef, EvidenceStatus


def add_fact(
    facts: list[Fact],
    prefix: str,
    name: str,
    value: JsonValue,
    evidence: list[EvidenceRef],
) -> None:
    """Append a fact with the next ID in the list, for example "F-003" or "R-012".

    Facts built here by Python point at fields that are known to exist, so they
    are VERIFIED. Facts proposed by the LLM are checked by the evidence validator.
    """
    fact_id = f"{prefix}-{len(facts) + 1:03d}"
    facts.append(
        Fact(
            fact_id=fact_id,
            name=name,
            value=value,
            evidence=evidence,
            evidence_status=EvidenceStatus.VERIFIED,
        )
    )
