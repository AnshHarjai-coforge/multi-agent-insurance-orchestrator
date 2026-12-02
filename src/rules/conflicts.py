"""Find where the application disagrees with the outside records (PRD F.2 step 5).

Each conflict cites both sides: the application field and the record fields. The
LLM may explain a conflict later, but it can never resolve one.
"""

from src.rules.policy import HistoryRules
from src.rules.record_facts import in_window
from src.schemas.application import NormalizedApplication
from src.schemas.enrichment import Conflict, ConflictSeverity, ConflictType
from src.schemas.evidence import EvidenceRef, EvidenceStatus
from src.schemas.sources import ClaimsRecord, LicenseStatus, MvrRecord, VehicleRecord


def add_conflict(
    conflicts: list[Conflict],
    conflict_type: ConflictType,
    severities: dict[ConflictType, ConflictSeverity],
    description: str,
    evidence: list[EvidenceRef],
) -> None:
    """Append a conflict with the next ID ("CF-01", ...) and its policy severity."""
    conflicts.append(
        Conflict(
            conflict_id=f"CF-{len(conflicts) + 1:02d}",
            conflict_type=conflict_type,
            severity=severities[conflict_type],
            description=description,
            evidence=evidence,
            evidence_status=EvidenceStatus.VERIFIED,
        )
    )


def check_accidents(
    conflicts: list[Conflict],
    application: NormalizedApplication,
    claims: ClaimsRecord,
    history: HistoryRules,
    severities: dict[ConflictType, ConflictSeverity],
) -> None:
    """Flag fewer disclosed accidents than at-fault claims in the disclosure window.

    Every at-fault claim counts here, whatever it paid: the applicant was asked
    about accidents, not about large ones.
    """
    if application.disclosures is None or application.disclosures.accidents_5y is None:
        return
    disclosed = application.disclosures.accidents_5y
    submitted_on = application.submitted_at.date()
    app_id = application.application_id
    evidence = [EvidenceRef(source_id=app_id, field_path="/disclosures/accidents_5y")]
    found = 0
    for index in range(len(claims.claims)):
        claim = claims.claims[index]
        is_at_fault = claim.fault in history.at_fault_codes
        if is_at_fault and in_window(
            claim.date_of_loss, submitted_on, history.disclosure_months
        ):
            found = found + 1
            path = f"/claims/{index}"
            evidence.append(EvidenceRef(source_id=claims.record_id, field_path=path))
    if disclosed < found:
        description = (
            f"Disclosed {disclosed} accidents in 5 years; the claims history shows "
            f"{found} at-fault accidents."
        )
        add_conflict(
            conflicts,
            ConflictType.UNDISCLOSED_ACCIDENT,
            severities,
            description,
            evidence,
        )


def check_violations(
    conflicts: list[Conflict],
    application: NormalizedApplication,
    mvr: MvrRecord,
    history: HistoryRules,
    severities: dict[ConflictType, ConflictSeverity],
) -> None:
    """Flag fewer disclosed violations than the driving record shows in the window."""
    if application.disclosures is None or application.disclosures.violations_5y is None:
        return
    disclosed = application.disclosures.violations_5y
    submitted_on = application.submitted_at.date()
    app_id = application.application_id
    evidence = [EvidenceRef(source_id=app_id, field_path="/disclosures/violations_5y")]
    found = 0
    for index in range(len(mvr.violations)):
        violation = mvr.violations[index]
        if in_window(violation.violation_date, submitted_on, history.disclosure_months):
            found = found + 1
            path = f"/violations/{index}"
            evidence.append(EvidenceRef(source_id=mvr.record_id, field_path=path))
    if disclosed < found:
        description = (
            f"Disclosed {disclosed} violations in 5 years; the driving record shows "
            f"{found}."
        )
        add_conflict(
            conflicts,
            ConflictType.UNDISCLOSED_VIOLATION,
            severities,
            description,
            evidence,
        )


def check_suspension(
    conflicts: list[Conflict],
    application: NormalizedApplication,
    mvr: MvrRecord,
    severities: dict[ConflictType, ConflictSeverity],
) -> None:
    """Flag a suspended or revoked license that the applicant did not disclose."""
    disclosures = application.disclosures
    if disclosures is None or disclosures.license_suspended_ever is not False:
        return
    if mvr.license_status not in [LicenseStatus.SUSPENDED, LicenseStatus.REVOKED]:
        return
    app_id = application.application_id
    path = "/disclosures/license_suspended_ever"
    evidence = [
        EvidenceRef(source_id=app_id, field_path=path),
        EvidenceRef(source_id=mvr.record_id, field_path="/license_status"),
    ]
    description = (
        "Said the license was never suspended; the driving record shows it "
        f"{mvr.license_status.value}."
    )
    add_conflict(
        conflicts,
        ConflictType.UNDISCLOSED_SUSPENSION,
        severities,
        description,
        evidence,
    )


def check_dui(
    conflicts: list[Conflict],
    application: NormalizedApplication,
    mvr: MvrRecord,
    history: HistoryRules,
    severities: dict[ConflictType, ConflictSeverity],
) -> None:
    """Flag any DUI on the record when the applicant said they never had one."""
    disclosures = application.disclosures
    if disclosures is None or disclosures.dui_ever is not False:
        return
    app_id = application.application_id
    evidence = [EvidenceRef(source_id=app_id, field_path="/disclosures/dui_ever")]
    for index in range(len(mvr.violations)):
        if mvr.violations[index].acd_code in history.dui_codes:
            path = f"/violations/{index}"
            evidence.append(EvidenceRef(source_id=mvr.record_id, field_path=path))
    # The first entry is the disclosure; any more are DUIs on the record.
    if len(evidence) > 1:
        description = "Said there was never a DUI; the driving record shows one."
        add_conflict(
            conflicts, ConflictType.UNDISCLOSED_DUI, severities, description, evidence
        )


def check_garaging_zip(
    conflicts: list[Conflict],
    application: NormalizedApplication,
    vehicle: VehicleRecord,
    severities: dict[ConflictType, ConflictSeverity],
) -> None:
    """Flag a stated garaging ZIP that differs from the ZIP the car is registered in.

    This can be rate evasion: a cheaper ZIP stated than the one the car lives in.
    """
    garaging_zip = application.vehicle.garaging_zip
    if garaging_zip is None or garaging_zip == vehicle.registered_zip:
        return
    app_id = application.application_id
    evidence = [
        EvidenceRef(source_id=app_id, field_path="/vehicle/garaging_zip"),
        EvidenceRef(source_id=vehicle.record_id, field_path="/registered_zip"),
    ]
    description = (
        f"The car is said to be kept in ZIP {garaging_zip} but is registered in "
        f"ZIP {vehicle.registered_zip}."
    )
    add_conflict(
        conflicts,
        ConflictType.GARAGING_ZIP_MISMATCH,
        severities,
        description,
        evidence,
    )


def same_name(stated: str, recorded: str) -> bool:
    """Compare two names ignoring case, spaces and punctuation: "CX-5" is "CX5"."""
    stated_letters = ""
    for character in stated.upper():
        if character.isalnum():
            stated_letters = stated_letters + character
    recorded_letters = ""
    for character in recorded.upper():
        if character.isalnum():
            recorded_letters = recorded_letters + character
    return stated_letters == recorded_letters


def check_vehicle_description(
    conflicts: list[Conflict],
    application: NormalizedApplication,
    vehicle: VehicleRecord,
    severities: dict[ConflictType, ConflictSeverity],
) -> None:
    """Flag a stated year, make or model that differs from the VIN decode."""
    stated = application.vehicle
    app_id = application.application_id
    evidence = []
    if stated.year is not None and stated.year != vehicle.model_year:
        evidence.append(EvidenceRef(source_id=app_id, field_path="/vehicle/year"))
        evidence.append(
            EvidenceRef(source_id=vehicle.record_id, field_path="/model_year")
        )
    if stated.make is not None and not same_name(stated.make, vehicle.make):
        evidence.append(EvidenceRef(source_id=app_id, field_path="/vehicle/make"))
        evidence.append(EvidenceRef(source_id=vehicle.record_id, field_path="/make"))
    if stated.model is not None and not same_name(stated.model, vehicle.model):
        evidence.append(EvidenceRef(source_id=app_id, field_path="/vehicle/model"))
        evidence.append(EvidenceRef(source_id=vehicle.record_id, field_path="/model"))
    if evidence:
        description = (
            f"The application describes a {stated.year} {stated.make} {stated.model}; "
            f"the VIN decodes to a {vehicle.model_year} {vehicle.make} {vehicle.model}."
        )
        add_conflict(
            conflicts,
            ConflictType.VEHICLE_DESCRIPTION_MISMATCH,
            severities,
            description,
            evidence,
        )


def find_conflicts(
    application: NormalizedApplication,
    mvr: MvrRecord | None,
    claims: ClaimsRecord | None,
    vehicle: VehicleRecord | None,
    history: HistoryRules,
    severities: dict[ConflictType, ConflictSeverity],
) -> list[Conflict]:
    """Run every conflict check that has the record it needs; return the conflicts."""
    conflicts: list[Conflict] = []
    if claims is not None:
        check_accidents(conflicts, application, claims, history, severities)
    if mvr is not None:
        check_violations(conflicts, application, mvr, history, severities)
        check_suspension(conflicts, application, mvr, severities)
        check_dui(conflicts, application, mvr, history, severities)
    if vehicle is not None:
        check_garaging_zip(conflicts, application, vehicle, severities)
        check_vehicle_description(conflicts, application, vehicle, severities)
    return conflicts
