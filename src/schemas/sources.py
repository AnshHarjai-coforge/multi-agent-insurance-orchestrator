"""Records from the four outside data sources that Enrichment looks up.

Each shape follows its real-world counterpart, simplified:

- MVR: the state motor vehicle report, with AAMVA ACD violation codes.
- Claims: a C.L.U.E.-style claims history covering 7 years.
- Vehicle: an NHTSA-style VIN decode with a crash-test rating and a theft index.
- Territory: a ZIP code's rating territory and relativity.
"""

from datetime import date
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel


class SourceType(StrEnum):
    """Where a piece of evidence comes from: the application or one of the sources."""

    APPLICATION = "application"
    MVR = "mvr"
    CLAIMS = "claims"
    VEHICLE = "vehicle"
    TERRITORY = "territory"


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


class MvrSubject(BaseModel):
    """The driver the MVR belongs to."""

    license_number: str
    license_state: str
    full_name: str
    date_of_birth: date


class Suspension(BaseModel):
    """Details of a current license suspension."""

    suspension_type: SuspensionType
    reason: str
    effective_date: date
    reinstatement_eligible_date: date | None


class LicenseInfo(BaseModel):
    """The license itself: class, status and any suspension."""

    license_class: str
    status: LicenseStatus
    expiration_date: date
    suspension: Suspension | None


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
    """A motor vehicle report, found by license number and state."""

    record_id: str
    # A fixed value, so a record placed in the wrong file is rejected on load.
    source_type: Literal["mvr"]
    report_date: date
    subject: MvrSubject
    license: LicenseInfo
    violations: list[Violation]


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


class ClaimsSubject(BaseModel):
    """The person the claims history belongs to."""

    license_number: str
    date_of_birth: date
    full_name: str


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
    """A claims history report, found by license number and date of birth."""

    record_id: str
    # A fixed value, so a record placed in the wrong file is rejected on load.
    source_type: Literal["claims"]
    report_date: date
    lookback_years: int
    subject: ClaimsSubject
    claims: list[Claim]


class Registration(BaseModel):
    """Where the vehicle is registered."""

    state: str
    zip: str


class VehicleRecord(BaseModel):
    """A vehicle registry entry and VIN decode, found by VIN."""

    record_id: str
    # A fixed value, so a record placed in the wrong file is rejected on load.
    source_type: Literal["vehicle"]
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
    registration: Registration


class RiskTier(StrEnum):
    """A territory's risk level, derived from its relativity."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class TerritoryRecord(BaseModel):
    """A rating territory, found by ZIP code. This is shared reference data."""

    record_id: str
    # A fixed value, so a record placed in the wrong file is rejected on load.
    source_type: Literal["territory"]
    zip: str
    state: str
    territory_code: str
    # Expected losses compared with the state average, where 1.00 is average.
    relativity: float
    risk_tier: RiskTier
