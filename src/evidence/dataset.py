"""Check the synthetic dataset, and read one scenario's application for a run.

The checks make sure every file loads and the files agree with each other. Each
check returns a list of problems as plain text, so a caller can print them all at
once instead of stopping at the first one.
"""

import json
from pathlib import Path

from pydantic import BaseModel, JsonValue, ValidationError

from src.schemas.application import RawApplication
from src.schemas.scenario import Scenario, ScenarioCatalogue
from src.schemas.sources import ClaimsRecord, MvrRecord, TerritoryRecord, VehicleRecord

# Each source file, and the shape every record in it must have.
SOURCE_FILES: dict[str, type[BaseModel]] = {
    "mvr_records.json": MvrRecord,
    "claims_history.json": ClaimsRecord,
    "vehicle_registry.json": VehicleRecord,
    "territory_factors.json": TerritoryRecord,
}


def describe_validation_error(name: str, error: ValidationError) -> list[str]:
    """Turn a Pydantic error into one line per bad field, with the field's path."""
    problems = []
    for detail in error.errors():
        path_parts = []
        for part in detail["loc"]:
            path_parts.append(str(part))
        problems.append(f"{name}: {'/'.join(path_parts)}: {detail['msg']}")
    return problems


def read_json(path: Path) -> object:
    """Read a JSON file. Raises ValueError (JSONDecodeError) if it is not valid JSON."""
    return json.loads(path.read_text())


def check_application_file(path: Path) -> list[str]:
    """Check one application file loads and its ID matches its file name."""
    try:
        application = RawApplication.model_validate(read_json(path))
    # ValidationError is a kind of ValueError, so it must be caught first.
    except ValidationError as error:
        return describe_validation_error(path.name, error)
    except ValueError as error:
        return [f"{path.name}: not valid JSON: {error}"]
    if application.application_id != path.stem:
        return [f"{path.name}: application_id is {application.application_id}"]
    return []


def check_applications(applications_dir: Path) -> list[str]:
    """Check every application file in the folder."""
    problems = []
    paths = sorted(applications_dir.glob("*.json"))
    if not paths:
        problems.append(f"{applications_dir}: no application files found")
    for path in paths:
        problems = problems + check_application_file(path)
    return problems


def check_source_file(path: Path, model: type[BaseModel]) -> list[str]:
    """Check a source file is a list of valid records with unique record IDs."""
    try:
        data = read_json(path)
    except (OSError, ValueError) as error:
        return [f"{path.name}: cannot be read as JSON: {error}"]
    if not isinstance(data, list):
        return [f"{path.name}: must hold a list of records"]
    problems: list[str] = []
    seen_ids = []
    for index in range(len(data)):
        name = f"{path.name}[{index}]"
        try:
            model.model_validate(data[index])
        except ValidationError as error:
            problems = problems + describe_validation_error(name, error)
            continue
        # Every source shape has a record_id, so a valid record always has one.
        record_id = data[index]["record_id"]
        if record_id in seen_ids:
            problems.append(f"{name}: record_id {record_id} is used more than once")
        seen_ids.append(record_id)
    return problems


def check_sources(sources_dir: Path) -> list[str]:
    """Check all four source files."""
    problems: list[str] = []
    for file_name in SOURCE_FILES:
        problems = problems + check_source_file(
            sources_dir / file_name, SOURCE_FILES[file_name]
        )
    return problems


def check_scenario_links(
    catalogue: ScenarioCatalogue, applications_dir: Path
) -> list[str]:
    """Check scenario IDs are unique and each scenario's application file exists."""
    problems = []
    seen_ids = []
    for scenario in catalogue.scenarios:
        if scenario.scenario_id in seen_ids:
            problems.append(f"scenarios.json: {scenario.scenario_id} is used twice")
        seen_ids.append(scenario.scenario_id)
        if not (applications_dir / scenario.application_file).is_file():
            problems.append(
                f"scenarios.json: {scenario.scenario_id} names a missing file "
                f"{scenario.application_file}"
            )
    return problems


def check_scenarios(scenarios_path: Path, applications_dir: Path) -> list[str]:
    """Check the scenario catalogue loads and points at real application files."""
    try:
        catalogue = ScenarioCatalogue.model_validate(read_json(scenarios_path))
    # ValidationError is a kind of ValueError, so it must be caught first.
    except ValidationError as error:
        return describe_validation_error(scenarios_path.name, error)
    except (OSError, ValueError) as error:
        return [f"{scenarios_path.name}: cannot be read as JSON: {error}"]
    return check_scenario_links(catalogue, applications_dir)


def check_invalid_fixtures(invalid_dir: Path) -> list[str]:
    """Check every deliberately broken application is rejected, as designed."""
    problems = []
    for path in sorted(invalid_dir.glob("*.json")):
        try:
            RawApplication.model_validate(read_json(path))
        except ValueError:
            # Rejected, as intended: either bad JSON or a ValidationError.
            continue
        problems.append(f"invalid/{path.name}: loaded, but it should be rejected")
    return problems


def check_dataset(data_dir: Path) -> list[str]:
    """Run every dataset check and return all problems found (empty means valid)."""
    applications_dir = data_dir / "applications"
    return (
        check_applications(applications_dir)
        + check_sources(data_dir / "sources")
        + check_scenarios(data_dir / "scenarios.json", applications_dir)
        + check_invalid_fixtures(data_dir / "invalid")
    )


def load_scenario_application(
    synthetic_data_dir: Path, scenario_id: str
) -> dict[str, JsonValue]:
    """Return the application a scenario runs, as the plain dict a case receives.

    Raises:
        ValueError: no scenario has this ID.
    """
    scenario = load_scenario(synthetic_data_dir, scenario_id)
    application_path = synthetic_data_dir / "applications" / scenario.application_file
    application: dict[str, JsonValue] = json.loads(application_path.read_text())
    return application


def load_scenario(synthetic_data_dir: Path, scenario_id: str) -> Scenario:
    """Return one scenario from the catalogue, with its expected result.

    Raises:
        ValueError: no scenario has this ID.
    """
    for scenario in load_catalogue(synthetic_data_dir).scenarios:
        if scenario.scenario_id == scenario_id:
            return scenario
    raise ValueError(f"unknown scenario {scenario_id}")


def load_catalogue(synthetic_data_dir: Path) -> ScenarioCatalogue:
    """Return the whole scenario catalogue, data/synthetic/scenarios.json."""
    path = synthetic_data_dir / "scenarios.json"
    return ScenarioCatalogue.model_validate_json(path.read_text())
