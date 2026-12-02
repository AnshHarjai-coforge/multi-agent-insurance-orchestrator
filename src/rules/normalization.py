"""Tidy up a submitted application and work out the driver's age and experience.

Values that Intake found missing or invalid become None, so no later step can use
a bad value by accident.
"""

from datetime import date, datetime

from src.schemas.application import (
    Disclosures,
    NormalizedApplicant,
    NormalizedApplication,
    NormalizedVehicle,
    PriorInsurance,
    RawApplicant,
    RawApplication,
    RawVehicle,
)


def clean_text(value: str | None) -> str | None:
    """Trim the spaces around a text; an empty text counts as missing (None)."""
    if value is None:
        return None
    cleaned = value.strip()
    if cleaned == "":
        return None
    return cleaned


def clean_code(value: str | None) -> str | None:
    """Trim and upper-case a code such as a VIN or a state, so "oh " becomes "OH"."""
    cleaned = clean_text(value)
    if cleaned is None:
        return None
    return cleaned.upper()


def parse_date(value: str | None) -> date | None:
    """Read a YYYY-MM-DD date; return None if it is missing or not a real date."""
    cleaned = clean_text(value)
    if cleaned is None:
        return None
    try:
        return datetime.strptime(cleaned, "%Y-%m-%d").date()
    except ValueError:
        # For example 1990-02-31; Intake reports it as an invalid format.
        return None


def whole_years_between(start: date, end: date) -> int:
    """Count the full years from start to end, the way a person's age is counted."""
    years = end.year - start.year
    # Take one off when this year's anniversary has not come yet.
    if (end.month, end.day) < (start.month, start.day):
        years = years - 1
    return years


def normalize_applicant(
    applicant: RawApplicant, unusable_paths: list[str]
) -> NormalizedApplicant:
    """Tidy the applicant section; unusable fields become None."""
    first_name = clean_text(applicant.first_name)
    if "/applicant/first_name" in unusable_paths:
        first_name = None
    last_name = clean_text(applicant.last_name)
    if "/applicant/last_name" in unusable_paths:
        last_name = None
    date_of_birth = parse_date(applicant.date_of_birth)
    if "/applicant/date_of_birth" in unusable_paths:
        date_of_birth = None
    license_number = clean_code(applicant.license_number)
    if "/applicant/license_number" in unusable_paths:
        license_number = None
    license_state = clean_code(applicant.license_state)
    if "/applicant/license_state" in unusable_paths:
        license_state = None
    date_first_licensed = parse_date(applicant.date_first_licensed)
    if "/applicant/date_first_licensed" in unusable_paths:
        date_first_licensed = None
    return NormalizedApplicant(
        first_name=first_name,
        last_name=last_name,
        date_of_birth=date_of_birth,
        license_number=license_number,
        license_state=license_state,
        date_first_licensed=date_first_licensed,
        # No rule reads the home address, so it is kept exactly as submitted.
        address=applicant.address,
    )


def normalize_vehicle(
    vehicle: RawVehicle, unusable_paths: list[str]
) -> NormalizedVehicle:
    """Tidy the vehicle section; unusable fields become None."""
    vin = clean_code(vehicle.vin)
    if "/vehicle/vin" in unusable_paths:
        vin = None
    year = vehicle.year
    if "/vehicle/year" in unusable_paths:
        year = None
    make = clean_text(vehicle.make)
    if "/vehicle/make" in unusable_paths:
        make = None
    model = clean_text(vehicle.model)
    if "/vehicle/model" in unusable_paths:
        model = None
    primary_use = clean_text(vehicle.primary_use)
    if "/vehicle/primary_use" in unusable_paths:
        primary_use = None
    annual_mileage = vehicle.annual_mileage
    if "/vehicle/annual_mileage" in unusable_paths:
        annual_mileage = None
    garaging_zip = clean_text(vehicle.garaging_zip)
    if "/vehicle/garaging_zip" in unusable_paths:
        garaging_zip = None
    return NormalizedVehicle(
        vin=vin,
        year=year,
        make=make,
        model=model,
        primary_use=primary_use,
        annual_mileage=annual_mileage,
        garaging_zip=garaging_zip,
    )


def normalize_prior_insurance(
    prior: PriorInsurance | None, unusable_paths: list[str]
) -> PriorInsurance | None:
    """Copy the insurance history; unusable fields become None."""
    if prior is None:
        return None
    months_continuous = prior.months_continuous
    if "/prior_insurance/months_continuous" in unusable_paths:
        months_continuous = None
    lapse_days = prior.lapse_days
    if "/prior_insurance/lapse_days" in unusable_paths:
        lapse_days = None
    return PriorInsurance(
        currently_insured=prior.currently_insured,
        carrier=clean_text(prior.carrier),
        months_continuous=months_continuous,
        lapse_days=lapse_days,
    )


def normalize_disclosures(
    disclosures: Disclosures | None, unusable_paths: list[str]
) -> Disclosures | None:
    """Copy the applicant's disclosures; unusable counts become None."""
    if disclosures is None:
        return None
    accidents_5y = disclosures.accidents_5y
    if "/disclosures/accidents_5y" in unusable_paths:
        accidents_5y = None
    violations_5y = disclosures.violations_5y
    if "/disclosures/violations_5y" in unusable_paths:
        violations_5y = None
    return Disclosures(
        accidents_5y=accidents_5y,
        violations_5y=violations_5y,
        license_suspended_ever=disclosures.license_suspended_ever,
        dui_ever=disclosures.dui_ever,
    )


def normalize_application(
    raw: RawApplication, unusable_paths: list[str]
) -> NormalizedApplication:
    """Tidy the whole application and work out the driver's age and years licensed.

    Args:
        raw: the application as submitted.
        unusable_paths: JSON Pointers of the fields Intake found missing or invalid.
    """
    applicant = normalize_applicant(raw.applicant, unusable_paths)
    submitted_on = raw.submitted_at.date()
    driver_age = None
    if applicant.date_of_birth is not None:
        driver_age = whole_years_between(applicant.date_of_birth, submitted_on)
    years_licensed = None
    if applicant.date_first_licensed is not None:
        years_licensed = whole_years_between(
            applicant.date_first_licensed, submitted_on
        )
    return NormalizedApplication(
        application_id=raw.application_id,
        submitted_at=raw.submitted_at,
        applicant=applicant,
        vehicle=normalize_vehicle(raw.vehicle, unusable_paths),
        coverage_requested=raw.coverage_requested,
        prior_insurance=normalize_prior_insurance(raw.prior_insurance, unusable_paths),
        disclosures=normalize_disclosures(raw.disclosures, unusable_paths),
        applicant_statement=clean_text(raw.applicant_statement),
        driver_age=driver_age,
        years_licensed=years_licensed,
    )
