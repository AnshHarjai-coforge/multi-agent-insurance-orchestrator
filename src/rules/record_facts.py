"""Turn the outside records into facts, each citing the record fields behind it.

Events count only inside their lookback window, measured back from the submission
date to the day the event happened (PRD F.2 and the policy's [history] section).
"""

import calendar
from datetime import date

from src.rules.facts import add_fact
from src.rules.policy import HistoryRules
from src.schemas.common import Fact
from src.schemas.evidence import EvidenceRef
from src.schemas.sources import (
    ClaimsRecord,
    LicenseStatus,
    MvrRecord,
    SuspensionType,
    TerritoryRecord,
    VehicleRecord,
)


def months_before(day: date, months: int) -> date:
    """Return the date the given number of months before a day.

    When that month is shorter, the last day of the month is used, so 31 March
    minus one month is 28 (or 29) February.
    """
    # Count months from year 0, so going back across a year end is plain subtraction.
    month_number = day.year * 12 + (day.month - 1) - months
    year = month_number // 12
    month = month_number % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last_day))


def in_window(event_day: date, submitted_on: date, months: int) -> bool:
    """Say whether an event happened in the last `months` months before submission."""
    return months_before(submitted_on, months) <= event_day <= submitted_on


def add_count_fact(
    facts: list[Fact],
    name: str,
    counted: list[EvidenceRef],
    record_id: str,
    list_path: str,
) -> None:
    """Add a fact that counts events, citing each counted event.

    A count of zero cites the whole (possibly empty) list, so it still has evidence.
    """
    evidence = counted
    if not counted:
        evidence = [EvidenceRef(source_id=record_id, field_path=list_path)]
    add_fact(facts, "R", name, len(counted), evidence)


def add_violation_facts(
    facts: list[Fact], mvr: MvrRecord, submitted_on: date, history: HistoryRules
) -> None:
    """Count minor violations, major violations and DUIs inside their windows."""
    minor = []
    major = []
    dui = []
    for index in range(len(mvr.violations)):
        violation = mvr.violations[index]
        ref = EvidenceRef(source_id=mvr.record_id, field_path=f"/violations/{index}")
        when = violation.violation_date
        is_major = violation.acd_code in history.major_violation_codes
        if is_major and in_window(when, submitted_on, history.major_violation_months):
            major.append(ref)
        if not is_major and in_window(
            when, submitted_on, history.minor_violation_months
        ):
            minor.append(ref)
        is_dui = violation.acd_code in history.dui_codes
        if is_dui and in_window(when, submitted_on, history.dui_months):
            dui.append(ref)
    add_count_fact(facts, "minor_violations", minor, mvr.record_id, "/violations")
    add_count_fact(facts, "major_violations", major, mvr.record_id, "/violations")
    add_count_fact(facts, "dui_convictions", dui, mvr.record_id, "/violations")


def add_license_facts(facts: list[Fact], mvr: MvrRecord) -> None:
    """Add the license status, and whether a suspension was for driving or paperwork."""
    status_ref = EvidenceRef(source_id=mvr.record_id, field_path="/license_status")
    type_ref = EvidenceRef(source_id=mvr.record_id, field_path="/suspension_type")
    add_fact(facts, "R", "license_status", mvr.license_status.value, [status_ref])
    is_suspended = mvr.license_status == LicenseStatus.SUSPENDED
    for_driving = is_suspended and mvr.suspension_type == SuspensionType.DRIVING
    add_fact(
        facts,
        "R",
        "license_suspended_for_driving",
        for_driving,
        [status_ref, type_ref],
    )
    administrative = (
        is_suspended and mvr.suspension_type == SuspensionType.ADMINISTRATIVE
    )
    add_fact(
        facts,
        "R",
        "license_suspended_administrative",
        administrative,
        [status_ref, type_ref],
    )


def add_claims_facts(
    facts: list[Fact], claims: ClaimsRecord, submitted_on: date, history: HistoryRules
) -> None:
    """Count at-fault accidents and other paid claims inside their windows.

    Each claim counts once at most: an at-fault claim is an accident, and only the
    rest can be "other" claims. Claims that paid the minimum or less are ignored.
    """
    at_fault = []
    other = []
    for index in range(len(claims.claims)):
        claim = claims.claims[index]
        if claim.amount_paid <= history.min_claim_paid_usd:
            continue
        ref = EvidenceRef(source_id=claims.record_id, field_path=f"/claims/{index}")
        when = claim.date_of_loss
        is_at_fault = claim.fault in history.at_fault_codes
        if is_at_fault and in_window(
            when, submitted_on, history.at_fault_accident_months
        ):
            at_fault.append(ref)
        if not is_at_fault and in_window(
            when, submitted_on, history.other_claim_months
        ):
            other.append(ref)
    add_count_fact(facts, "at_fault_accidents", at_fault, claims.record_id, "/claims")
    add_count_fact(facts, "other_paid_claims", other, claims.record_id, "/claims")


def add_vehicle_facts(facts: list[Fact], vehicle: VehicleRecord) -> None:
    """Add the engine power, crash-test rating and theft index from the registry."""
    record_id = vehicle.record_id
    hp_ref = EvidenceRef(source_id=record_id, field_path="/engine_hp")
    add_fact(facts, "R", "vehicle_engine_hp", vehicle.engine_hp, [hp_ref])
    # An unrated model still gets a fact, with no value: "not rated" is known, so it
    # is not a missing input. The rating can only lower the score, so not having
    # it hides no risk.
    rating_ref = EvidenceRef(source_id=record_id, field_path="/ncap_overall_rating")
    rating = vehicle.ncap_overall_rating
    add_fact(facts, "R", "vehicle_safety_rating", rating, [rating_ref])
    theft_ref = EvidenceRef(source_id=record_id, field_path="/theft_index")
    add_fact(facts, "R", "vehicle_theft_index", vehicle.theft_index, [theft_ref])


def add_territory_fact(facts: list[Fact], territory: TerritoryRecord) -> None:
    """Add the risk tier of the territory where the car is kept."""
    ref = EvidenceRef(source_id=territory.record_id, field_path="/risk_tier")
    add_fact(facts, "R", "territory_risk_tier", territory.risk_tier.value, [ref])
