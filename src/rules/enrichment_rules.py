"""The Python half of the Enrichment agent (PRD F.2): look up, copy, derive, compare.

The Enrichment agent (Phase 4) calls run_enrichment_rules first, then asks the LLM
to interpret what was found.
"""

from datetime import date

from pydantic import JsonValue

from src.evidence.source_store import SourceStore
from src.rules.conflicts import find_conflicts
from src.rules.policy import HistoryRules, UnderwritingPolicy
from src.rules.record_facts import (
    add_claims_facts,
    add_license_facts,
    add_territory_fact,
    add_vehicle_facts,
    add_violation_facts,
)
from src.schemas.application import (
    NormalizedApplicant,
    NormalizedApplication,
    NormalizedVehicle,
)
from src.schemas.common import Fact, IssueSeverity
from src.schemas.enrichment import DataGap, EnrichmentResult, Lookup, LookupStatus
from src.schemas.sources import (
    ClaimsRecord,
    MvrRecord,
    SourceType,
    TerritoryRecord,
    VehicleRecord,
)

# Any one record from the four sources.
SourceRecord = MvrRecord | ClaimsRecord | VehicleRecord | TerritoryRecord

# What each lookup needs from the application; used to explain a lookup not run.
NEEDED_IDENTIFIERS = {
    SourceType.MVR: "the license number and state",
    SourceType.CLAIMS: "the license number and date of birth",
    SourceType.VEHICLE: "the VIN",
    SourceType.TERRITORY: "the garaging ZIP code",
}


def make_lookup(
    source_type: SourceType, lookup_key: dict[str, str], record_id: str | None
) -> Lookup:
    """Describe one lookup that ran: HIT with the record ID, or NO_HIT."""
    status = LookupStatus.NO_HIT
    if record_id is not None:
        status = LookupStatus.HIT
    return Lookup(
        source_type=source_type,
        lookup_key=lookup_key,
        status=status,
        record_id=record_id,
    )


def look_up_mvr(
    applicant: NormalizedApplicant, store: SourceStore, lookups: list[Lookup]
) -> MvrRecord | None:
    """Find the driving record and note the lookup; None if not found or not run."""
    if applicant.license_number is None or applicant.license_state is None:
        return None
    record = store.find_mvr(applicant.license_number, applicant.license_state)
    key = {
        "license_number": applicant.license_number,
        "license_state": applicant.license_state,
    }
    record_id = None
    if record is not None:
        record_id = record.record_id
    lookups.append(make_lookup(SourceType.MVR, key, record_id))
    return record


def look_up_claims(
    applicant: NormalizedApplicant, store: SourceStore, lookups: list[Lookup]
) -> ClaimsRecord | None:
    """Find the claims history and note the lookup; None if not found or not run."""
    if applicant.license_number is None or applicant.date_of_birth is None:
        return None
    record = store.find_claims(applicant.license_number, applicant.date_of_birth)
    key = {
        "license_number": applicant.license_number,
        "date_of_birth": applicant.date_of_birth.isoformat(),
    }
    record_id = None
    if record is not None:
        record_id = record.record_id
    lookups.append(make_lookup(SourceType.CLAIMS, key, record_id))
    return record


def look_up_vehicle(
    vehicle: NormalizedVehicle, store: SourceStore, lookups: list[Lookup]
) -> VehicleRecord | None:
    """Find the registry entry and note the lookup; None if not found or not run."""
    if vehicle.vin is None:
        return None
    record = store.find_vehicle(vehicle.vin)
    record_id = None
    if record is not None:
        record_id = record.record_id
    lookups.append(make_lookup(SourceType.VEHICLE, {"vin": vehicle.vin}, record_id))
    return record


def look_up_territory(
    zip_code: str | None, store: SourceStore, lookups: list[Lookup]
) -> TerritoryRecord | None:
    """Find the territory for a ZIP and note the lookup; None if not found or no ZIP."""
    if zip_code is None:
        return None
    record = store.find_territory(zip_code)
    record_id = None
    if record is not None:
        record_id = record.record_id
    lookups.append(make_lookup(SourceType.TERRITORY, {"zip": zip_code}, record_id))
    return record


def gap_reason(source_type: SourceType, lookups: list[Lookup]) -> str | None:
    """Say why a source is missing a record this case needs, or None if it is not.

    Every lookup of the source must find a record. The territory can be looked up
    twice (stated ZIP and registry ZIP); a miss on either one is a gap.
    """
    tried = []
    for lookup in lookups:
        if lookup.source_type == source_type:
            tried.append(lookup)
    if not tried:
        return f"not looked up: needs {NEEDED_IDENTIFIERS[source_type]}"
    for lookup in tried:
        if lookup.status == LookupStatus.NO_HIT:
            return f"no record found for {lookup.lookup_key}"
    return None


def find_data_gaps(lookups: list[Lookup], required: list[SourceType]) -> list[DataGap]:
    """List each source with no record: HIGH if the policy requires it, else MEDIUM."""
    gaps: list[DataGap] = []
    for source_type in NEEDED_IDENTIFIERS:
        reason = gap_reason(source_type, lookups)
        if reason is None:
            continue
        severity = IssueSeverity.MEDIUM
        if source_type in required:
            severity = IssueSeverity.HIGH
        gaps.append(
            DataGap(
                gap_id=f"DG-{len(gaps) + 1:02d}",
                source_type=source_type,
                severity=severity,
                reason=reason,
            )
        )
    return gaps


def copy_records(records: list[SourceRecord | None]) -> dict[str, JsonValue]:
    """Copy each found record as it is now, keyed by record ID.

    The copies are the case's evidence: the case can be audited later even if the
    source changes, and every citation is checked against them.
    """
    snapshots: dict[str, JsonValue] = {}
    for record in records:
        if record is not None:
            snapshots[record.record_id] = record.model_dump(mode="json")
    return snapshots


def build_record_facts(
    mvr: MvrRecord | None,
    claims: ClaimsRecord | None,
    vehicle: VehicleRecord | None,
    territory: TerritoryRecord | None,
    submitted_on: date,
    history: HistoryRules,
) -> list[Fact]:
    """Build the facts from every record that was found, numbered R-001 onwards."""
    facts: list[Fact] = []
    if mvr is not None:
        add_violation_facts(facts, mvr, submitted_on, history)
        add_license_facts(facts, mvr)
    if claims is not None:
        add_claims_facts(facts, claims, submitted_on, history)
    if vehicle is not None:
        add_vehicle_facts(facts, vehicle)
    if territory is not None:
        add_territory_fact(facts, territory)
    return facts


def run_enrichment_rules(
    application: NormalizedApplication,
    store: SourceStore,
    policy: UnderwritingPolicy,
) -> EnrichmentResult:
    """Look up the four sources, copy what was found, and derive facts and conflicts."""
    lookups: list[Lookup] = []
    mvr = look_up_mvr(application.applicant, store, lookups)
    claims = look_up_claims(application.applicant, store, lookups)
    vehicle = look_up_vehicle(application.vehicle, store, lookups)
    garaging_zip = application.vehicle.garaging_zip
    garaging_territory = look_up_territory(garaging_zip, store, lookups)
    scored_territory = garaging_territory
    registry_territory = None
    if vehicle is not None and vehicle.registered_zip != garaging_zip:
        registry_territory = look_up_territory(vehicle.registered_zip, store, lookups)
        # The record wins, even when the registry ZIP has no territory record: the
        # stated ZIP is never scored instead, so the territory becomes a missing
        # input (gate G4) and the mismatch a conflict.
        scored_territory = registry_territory
    records = [mvr, claims, vehicle, garaging_territory, registry_territory]
    history = policy.history
    return EnrichmentResult(
        lookups=lookups,
        source_snapshots=copy_records(records),
        record_facts=build_record_facts(
            mvr,
            claims,
            vehicle,
            scored_territory,
            application.submitted_at.date(),
            history,
        ),
        conflicts=find_conflicts(
            application, mvr, claims, vehicle, history, policy.conflict_severity
        ),
        data_gaps=find_data_gaps(lookups, policy.sources.required),
    )
