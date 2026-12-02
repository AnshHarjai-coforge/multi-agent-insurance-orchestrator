"""Records from the four outside data sources that Enrichment looks up.

The four main record classes (one per source file in data/synthetic/sources/):

1. MvrRecord        the state driving record, found by license number + state
2. ClaimsRecord     the claims history, found by license number + date of birth
3. VehicleRecord    the vehicle registry entry, found by VIN
4. TerritoryRecord  the area risk for a ZIP code, found by ZIP

Every other class in this file is a small piece of one of those four: a list of
allowed values, or one entry in a list (a violation, a claim). Each section below
starts with its pieces and ends with its main record class.
"""

from datetime import date
from enum import StrEnum

from pydantic import BaseModel


class SourceType(StrEnum):
    """The four sources, plus the application itself, as places evidence comes from."""

    APPLICATION = "application"
    MVR = "mvr"
    CLAIMS = "claims"
    VEHICLE = "vehicle"
    TERRITORY = "territory"


# ---------------------------------------------------------------------------------
# 1. Driving record (MVR)
# ---------------------------------------------------------------------------------


class LicenseStatus(StrEnum):
    """The license status values a state driving record reports."""

    VALID = "VALID"
    SUSPENDED = "SUSPENDED"
    REVOKED = "REVOKED"
    EXPIRED = "EXPIRED"


class SuspensionType(StrEnum):
    """Why a license was suspended, which decides between DENY and REFER."""

    # For example a DUI, reckless driving or too many points.
    DRIVING = "DRIVING"
    # For example unpaid fines or a missed court date.
    ADMINISTRATIVE = "ADMINISTRATIVE"


class Violation(BaseModel):
    """One conviction on the driving record."""

    violation_date: date
    conviction_date: date | None
    # The national AAMVA code, for example "S93" speeding or "A21" DUI (alcohol).
    # The policy file lists which codes count as major.
    acd_code: str
    description: str
    state_points: int


class MvrRecord(BaseModel):
    """MAIN RECORD 1: a state driving record, found by license number and state."""

    record_id: str
    report_date: date
    license_number: str
    license_state: str
    full_name: str
    date_of_birth: date
    license_class: str
    license_status: LicenseStatus
    license_expiration_date: date
    # Both None unless the license is suspended.
    suspension_type: SuspensionType | None
    suspension_reason: str | None
    violations: list[Violation]


# ---------------------------------------------------------------------------------
# 2. Claims history
# ---------------------------------------------------------------------------------


class ClaimType(StrEnum):
    """The kind of loss, using the industry's two-letter codes."""

    COLLISION = "CO"
    COMPREHENSIVE = "CP"
    GLASS = "GL"
    BODILY_INJURY = "BI"
    PROPERTY_DAMAGE = "PD"


class FaultCode(StrEnum):
    """Who was at fault, using the industry's two-letter codes."""

    AT_FAULT = "AF"
    PARTLY_AT_FAULT = "PF"
    NOT_AT_FAULT = "NF"
    UNDETERMINED = "UN"


class ClaimStatus(StrEnum):
    """Where a claim stands, using the industry's one-letter codes."""

    OPEN = "O"
    CLOSED = "C"
    # The insurer is recovering its money from the other side.
    SUBROGATION = "S"
    WITHDRAWN = "W"


class SubjectRole(StrEnum):
    """How the person in the report was involved in a claim."""

    POLICYHOLDER = "POLICYHOLDER"
    VEHICLE_OPERATOR = "VEHICLE_OPERATOR"


class Claim(BaseModel):
    """One claim in the claims history. Amounts are whole US dollars."""

    claim_number: str
    date_of_loss: date
    claim_type: ClaimType
    fault: FaultCode
    amount_paid: int
    status: ClaimStatus
    subject_role: SubjectRole
    vin: str | None


class ClaimsRecord(BaseModel):
    """MAIN RECORD 2: a claims history, found by license number and date of birth."""

    record_id: str
    report_date: date
    license_number: str
    date_of_birth: date
    full_name: str
    # Covers the last 7 years; an empty list means "found, no claims".
    claims: list[Claim]


# ---------------------------------------------------------------------------------
# 3. Vehicle registry
# ---------------------------------------------------------------------------------


class VehicleRecord(BaseModel):
    """MAIN RECORD 3: a vehicle registry entry and VIN decode, found by VIN."""

    record_id: str
    vin: str
    model_year: int
    make: str
    model: str
    trim: str | None
    body_class: str
    engine_hp: int
    fuel_type: str
    # The overall crash-test stars from 1 to 5; None means the model was not rated.
    ncap_overall_rating: int | None
    # Theft claims compared with the average vehicle, where 100 is average.
    theft_index: int
    registered_state: str
    registered_zip: str


# ---------------------------------------------------------------------------------
# 4. Territory (area risk)
# ---------------------------------------------------------------------------------


class RiskTier(StrEnum):
    """A territory's risk level, derived from its relativity."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class TerritoryRecord(BaseModel):
    """MAIN RECORD 4: a rating territory, found by ZIP code. Shared reference data."""

    record_id: str
    zip: str
    state: str
    territory_code: str
    # Expected losses compared with the state average, where 1.00 is average.
    relativity: float
    risk_tier: RiskTier
