"""The dataset checker itself: each kind of broken data is reported."""

import json
import shutil
from pathlib import Path

from src.evidence.dataset import check_dataset
from tests.helpers import SYNTHETIC_DIR


def copy_dataset(folder: Path) -> Path:
    """Copy the real dataset into a temporary folder that a test may change."""
    copy = folder / "synthetic"
    shutil.copytree(SYNTHETIC_DIR, copy)
    return copy


def edit_json(path: Path, key: str, value: object) -> None:
    """Change one top-level key in a JSON object file."""
    data = json.loads(path.read_text())
    data[key] = value
    path.write_text(json.dumps(data))


def test_application_id_not_matching_file_name_is_reported(tmp_path):
    data_dir = copy_dataset(tmp_path)
    edit_json(data_dir / "applications/APP-1001.json", "application_id", "APP-2001")

    problems = check_dataset(data_dir)

    assert problems == ["APP-1001.json: application_id is APP-2001"]


def test_duplicate_record_id_is_reported(tmp_path):
    data_dir = copy_dataset(tmp_path)
    path = data_dir / "sources/territory_factors.json"
    records = json.loads(path.read_text())
    records[1]["record_id"] = records[0]["record_id"]
    path.write_text(json.dumps(records))

    problems = check_dataset(data_dir)

    assert problems == [
        "territory_factors.json[1]: record_id TER-43017 is used more than once"
    ]


def test_bad_source_field_is_reported_with_its_path(tmp_path):
    data_dir = copy_dataset(tmp_path)
    path = data_dir / "sources/claims_history.json"
    records = json.loads(path.read_text())
    records[1]["claims"][0]["fault"] = "YES"
    path.write_text(json.dumps(records))

    problems = check_dataset(data_dir)

    assert len(problems) == 1
    assert problems[0].startswith("claims_history.json[1]: claims/0/fault:")


def test_invalid_fixture_that_loads_is_reported(tmp_path):
    data_dir = copy_dataset(tmp_path)
    shutil.copy(
        data_dir / "applications/APP-1001.json",
        data_dir / "invalid/accidentally_valid.json",
    )

    problems = check_dataset(data_dir)

    assert problems == [
        "invalid/accidentally_valid.json: loaded, but it should be rejected"
    ]


def test_scenario_with_missing_application_file_is_reported(tmp_path):
    data_dir = copy_dataset(tmp_path)
    (data_dir / "applications/APP-1013.json").unlink()

    problems = check_dataset(data_dir)

    assert problems == ["scenarios.json: SCN-13 names a missing file APP-1013.json"]


def test_application_with_a_wrong_section_shape_is_reported(tmp_path):
    data_dir = copy_dataset(tmp_path)
    edit_json(data_dir / "applications/APP-1001.json", "applicant", "Jordan")

    problems = check_dataset(data_dir)

    assert problems[0].startswith("APP-1001.json: applicant:")


def test_application_that_is_not_json_is_reported(tmp_path):
    data_dir = copy_dataset(tmp_path)
    (data_dir / "applications/APP-1001.json").write_text("{not json")

    problems = check_dataset(data_dir)

    assert problems[0].startswith("APP-1001.json: not valid JSON:")


def test_empty_applications_folder_is_reported(tmp_path):
    data_dir = copy_dataset(tmp_path)
    for path in (data_dir / "applications").glob("*.json"):
        path.unlink()

    problems = check_dataset(data_dir)

    assert problems[0].endswith("applications: no application files found")


def test_source_file_that_is_not_json_is_reported(tmp_path):
    data_dir = copy_dataset(tmp_path)
    (data_dir / "sources/mvr_records.json").write_text("[not json")

    problems = check_dataset(data_dir)

    assert problems[0].startswith("mvr_records.json: cannot be read as JSON:")


def test_source_file_that_is_not_a_list_is_reported(tmp_path):
    data_dir = copy_dataset(tmp_path)
    (data_dir / "sources/mvr_records.json").write_text("{}")

    problems = check_dataset(data_dir)

    assert problems == ["mvr_records.json: must hold a list of records"]


def test_scenario_id_used_twice_is_reported(tmp_path):
    data_dir = copy_dataset(tmp_path)
    path = data_dir / "scenarios.json"
    catalogue = json.loads(path.read_text())
    catalogue["scenarios"][1]["scenario_id"] = "SCN-01"
    path.write_text(json.dumps(catalogue))

    problems = check_dataset(data_dir)

    assert problems == ["scenarios.json: SCN-01 is used twice"]


def test_scenarios_file_with_a_wrong_shape_is_reported(tmp_path):
    data_dir = copy_dataset(tmp_path)
    edit_json(data_dir / "scenarios.json", "scenarios", "none")

    problems = check_dataset(data_dir)

    assert problems[0].startswith("scenarios.json: scenarios:")


def test_scenarios_file_that_is_not_json_is_reported(tmp_path):
    data_dir = copy_dataset(tmp_path)
    (data_dir / "scenarios.json").write_text("{not json")

    problems = check_dataset(data_dir)

    assert problems[0].startswith("scenarios.json: cannot be read as JSON:")
