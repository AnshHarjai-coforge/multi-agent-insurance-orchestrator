from pathlib import Path

import pytest
from pydantic import ValidationError

from src.rules.policy import (
    Operator,
    PolicyError,
    check_policy_file,
    load_policy,
)
from src.schemas.enrichment import ConflictSeverity, ConflictType
from src.schemas.sources import SourceType
from tests.helpers import POLICY_PATH


def write_changed_policy(folder: Path, old: str, new: str) -> Path:
    """Copy the real policy into a temporary file with one piece of text replaced."""
    text = POLICY_PATH.read_text()
    assert old in text
    changed_file = folder / "policy.toml"
    changed_file.write_text(text.replace(old, new, 1))
    return changed_file


def test_real_policy_loads():
    policy = load_policy(POLICY_PATH)

    assert policy.meta.policy_version == "2026.12-illustrative"


def test_real_policy_has_the_agreed_bands():
    policy = load_policy(POLICY_PATH)

    assert policy.score.base == 20
    assert policy.bands.approve_max == 39
    assert policy.bands.deny_min == 65
    assert policy.bands.borderline_margin == 3


def test_real_policy_reads_between_rule_as_two_numbers():
    policy = load_policy(POLICY_PATH)

    rule = policy.rules[1]

    assert rule.id == "R-DRIVER-21-TO-24"
    assert rule.operator == Operator.BETWEEN
    assert rule.value == [21, 24]


def test_real_policy_reads_false_as_a_boolean():
    policy = load_policy(POLICY_PATH)

    rule = policy.rules[-1]

    assert rule.id == "R-NO-PRIOR-INSURANCE"
    assert rule.value is False


def test_duplicate_rule_id_is_rejected(tmp_path):
    policy_file = write_changed_policy(
        tmp_path, 'id = "R-DRIVER-21-TO-24"', 'id = "R-DRIVER-UNDER-21"'
    )

    with pytest.raises(PolicyError, match="R-DRIVER-UNDER-21"):
        load_policy(policy_file)


def test_overlapping_bands_are_rejected(tmp_path):
    policy_file = write_changed_policy(tmp_path, "deny_min = 65", "deny_min = 30")

    with pytest.raises(PolicyError, match="bands"):
        load_policy(policy_file)


def test_unknown_operator_is_rejected(tmp_path):
    policy_file = write_changed_policy(tmp_path, 'operator = "lt"', 'operator = "less"')

    with pytest.raises(ValidationError):
        load_policy(policy_file)


def test_check_policy_file_reports_nothing_for_real_policy():
    problems = check_policy_file(POLICY_PATH)

    assert problems == []


def test_check_policy_file_reports_invalid_toml(tmp_path):
    policy_file = tmp_path / "broken.toml"
    policy_file.write_text("[meta\n")

    problems = check_policy_file(policy_file)

    assert "not valid TOML" in problems[0]


def test_check_policy_file_reports_missing_file(tmp_path):
    problems = check_policy_file(tmp_path / "missing.toml")

    assert "cannot read the file" in problems[0]


def test_real_policy_lists_mvr_and_claims_as_required_sources():
    policy = load_policy(POLICY_PATH)

    assert policy.sources.required == [SourceType.MVR, SourceType.CLAIMS]


def test_real_policy_rates_garaging_zip_mismatch_high():
    policy = load_policy(POLICY_PATH)

    severity = policy.conflict_severity[ConflictType.GARAGING_ZIP_MISMATCH]

    assert severity == ConflictSeverity.HIGH


def test_conflict_type_without_severity_is_rejected(tmp_path):
    policy_file = write_changed_policy(tmp_path, 'UNDISCLOSED_DUI = "HIGH"\n', "")

    with pytest.raises(PolicyError, match="UNDISCLOSED_DUI"):
        load_policy(policy_file)


def test_unknown_required_source_is_rejected(tmp_path):
    policy_file = write_changed_policy(
        tmp_path, 'required = ["mvr", "claims"]', 'required = ["mvr", "credit"]'
    )

    with pytest.raises(ValidationError):
        load_policy(policy_file)


def test_base_score_outside_the_range_is_rejected(tmp_path):
    changed = write_changed_policy(tmp_path, "base = 20", "base = 120")

    problems = check_policy_file(changed)

    assert "base score 120 is outside 0-100" in problems[0]


def test_policy_file_that_is_not_toml_is_reported(tmp_path):
    broken = tmp_path / "policy.toml"
    broken.write_text("[score\nbase = 20")

    problems = check_policy_file(broken)

    assert "not valid TOML" in problems[0]


def test_policy_value_of_the_wrong_type_is_reported(tmp_path):
    changed = write_changed_policy(tmp_path, "base = 20", 'base = "twenty"')

    problems = check_policy_file(changed)

    assert "score.base" in problems[0]
