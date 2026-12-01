"""The insurance application: the form as submitted, and the cleaned-up version.

The layout follows the industry-standard personal auto application form (ACORD 90),
simplified to one driver and one vehicle.
"""

from datetime import date, datetime

from pydantic import BaseModel


class Address(BaseModel):
    """The applicant's home address."""

    street: str | None = None
    city: str | None = None
    state: str | None = None
    zip: str | None = None


class RawApplicant(BaseModel):
    """The applicant section exactly as submitted.

    Every field may be missing, because a missing field is a business problem that
    Intake reports, not a reason to reject the upload.
    """

    first_name: str | None = None
    last_name: str | None = None
    # Dates stay as text here so an impossible date such as 1990-02-31 still loads;
    # Intake then reports it as an invalid format instead of the upload failing.
    date_of_birth: str | None = None
    license_number: str | None = None
    license_state: str | None = None
    date_first_licensed: str | None = None
    address: Address | None = None


class RawVehicle(BaseModel):
    """The vehicle section exactly as submitted."""

    vin: str | None = None
    year: int | None = None
    make: str | None = None
    model: str | None = None
    # For example "commute" or "pleasure".
    primary_use: str | None = None
    annual_mileage: int | None = None
    # The ZIP code where the car is kept overnight; it decides the rating territory.
    garaging_zip: str | None = None


class CoverageRequested(BaseModel):
    """The cover the applicant asks for. Amounts are whole US dollars."""

    bodily_injury_per_person: int | None = None
    bodily_injury_per_accident: int | None = None
    property_damage: int | None = None
    comprehensive_deductible: int | None = None
    collision_deductible: int | None = None


class PriorInsurance(BaseModel):
    """The applicant's insurance history."""

    currently_insured: bool | None = None
    carrier: str | None = None
    months_continuous: int | None = None
    # Days without cover between the last policy and this application.
    lapse_days: int | None = None


class Disclosures(BaseModel):
    """What the applicant says about their own driving history."""

    accidents_5y: int | None = None
    violations_5y: int | None = None
    license_suspended_ever: bool | None = None
    dui_ever: bool | None = None


class RawApplication(BaseModel):
    """A submitted application, checked only for structure.

    The identity fields, the timestamp and the two main sections are required:
    without them there is no case to work on. Everything else may be missing or
    nonsensical; Intake finds and reports those problems.
    """

    application_id: str
    submitted_at: datetime
    product: str
    applicant: RawApplicant
    vehicle: RawVehicle
    coverage_requested: CoverageRequested | None = None
    prior_insurance: PriorInsurance | None = None
    disclosures: Disclosures | None = None
    applicant_statement: str | None = None


class NormalizedApplicant(BaseModel):
    """The applicant section after Intake has cleaned it; unusable values are None."""

    first_name: str | None
    last_name: str | None
    date_of_birth: date | None
    license_number: str | None
    license_state: str | None
    date_first_licensed: date | None
    address: Address | None


class NormalizedVehicle(BaseModel):
    """The vehicle section after Intake has cleaned it; unusable values are None."""

    vin: str | None
    year: int | None
    make: str | None
    model: str | None
    primary_use: str | None
    annual_mileage: int | None
    garaging_zip: str | None


class NormalizedApplication(BaseModel):
    """The application after Intake: real dates, tidy text, and derived values."""

    application_id: str
    submitted_at: datetime
    product: str
    applicant: NormalizedApplicant
    vehicle: NormalizedVehicle
    coverage_requested: CoverageRequested | None
    prior_insurance: PriorInsurance | None
    disclosures: Disclosures | None
    applicant_statement: str | None
    # Worked out from the dates, as of submitted_at.
    driver_age: int | None
    years_licensed: int | None
