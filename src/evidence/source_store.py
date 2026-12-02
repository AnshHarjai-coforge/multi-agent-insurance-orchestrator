"""Read-only access to the four synthetic outside sources (PRD F.2).

Each source is found by the identifiers on the application, never by record ID,
as a real lookup would work. That is what makes "no record found" possible, and
what keeps one applicant from seeing another applicant's records.
"""

import json
from datetime import date
from pathlib import Path

from src.schemas.sources import ClaimsRecord, MvrRecord, TerritoryRecord, VehicleRecord


class SourceStore:
    """The four source files, loaded once and searched by their keys.

    To use a database or an HTTP service instead, write a class with the same
    methods (PRD P.3).
    """

    def __init__(self, sources_dir: Path) -> None:
        """Load and check every record in the four source files.

        Raises:
            OSError: a source file cannot be read.
            ValueError: a file is not valid JSON, or a record has the wrong shape.
        """
        self.mvr_records: list[MvrRecord] = []
        for item in read_records(sources_dir / "mvr_records.json"):
            self.mvr_records.append(MvrRecord.model_validate(item))
        self.claims_records: list[ClaimsRecord] = []
        for item in read_records(sources_dir / "claims_history.json"):
            self.claims_records.append(ClaimsRecord.model_validate(item))
        self.vehicle_records: list[VehicleRecord] = []
        for item in read_records(sources_dir / "vehicle_registry.json"):
            self.vehicle_records.append(VehicleRecord.model_validate(item))
        self.territory_records: list[TerritoryRecord] = []
        for item in read_records(sources_dir / "territory_factors.json"):
            self.territory_records.append(TerritoryRecord.model_validate(item))

    def find_mvr(self, license_number: str, license_state: str) -> MvrRecord | None:
        """Return the driving record for this license, or None if there is none."""
        for record in self.mvr_records:
            # The state matters: the same number in another state is another person.
            if (
                record.license_number == license_number
                and record.license_state == license_state
            ):
                return record
        return None

    def find_claims(
        self, license_number: str, date_of_birth: date
    ) -> ClaimsRecord | None:
        """Return the claims history for this driver, or None if there is none."""
        for record in self.claims_records:
            if (
                record.license_number == license_number
                and record.date_of_birth == date_of_birth
            ):
                return record
        return None

    def find_vehicle(self, vin: str) -> VehicleRecord | None:
        """Return the registry entry for this VIN, or None if there is none."""
        for record in self.vehicle_records:
            if record.vin == vin:
                return record
        return None

    def find_territory(self, zip_code: str) -> TerritoryRecord | None:
        """Return the territory for this ZIP code, or None if there is none."""
        for record in self.territory_records:
            if record.zip == zip_code:
                return record
        return None

    def has_record(self, record_id: str) -> bool:
        """Say whether any source holds a record with this ID.

        The evidence checker uses this to tell "another applicant's record" apart
        from "a record that does not exist".
        """
        record_ids = []
        for mvr in self.mvr_records:
            record_ids.append(mvr.record_id)
        for claims in self.claims_records:
            record_ids.append(claims.record_id)
        for vehicle in self.vehicle_records:
            record_ids.append(vehicle.record_id)
        for territory in self.territory_records:
            record_ids.append(territory.record_id)
        return record_id in record_ids


def read_records(path: Path) -> list[object]:
    """Read one source file, which holds a JSON list of records.

    Raises:
        OSError: the file cannot be read.
        ValueError: the file is not valid JSON or does not hold a list.
    """
    data = json.loads(path.read_text())
    if not isinstance(data, list):
        raise ValueError(f"{path.name} must hold a list of records")
    return data
