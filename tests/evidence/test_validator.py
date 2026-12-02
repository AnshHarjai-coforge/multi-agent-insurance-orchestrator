import pytest

from src.evidence.validator import (
    check_ref,
    check_refs,
    evidence_status,
    read_pointer,
    values_match,
)
from src.schemas.evidence import EvidenceRef, EvidenceStatus
from tests.helpers import (
    load_application_raw,
    make_app_1004_snapshots,
    make_source_store,
)


def check_for_app_1004(ref, expected_value=None):
    """Check one pointer as if it were cited in the APP-1004 case."""
    return check_ref(
        ref,
        load_application_raw("APP-1004"),
        make_app_1004_snapshots(),
        make_source_store(),
        expected_value,
    )


# --- read_pointer ---


def test_read_pointer_follows_fields_and_list_indexes():
    document = {"claims": [{"fault": "AF"}]}

    value = read_pointer(document, "/claims/0/fault")

    assert value == "AF"


def test_read_pointer_with_empty_pointer_returns_whole_document():
    document = {"a": 1}

    value = read_pointer(document, "")

    assert value == document


def test_read_pointer_unescapes_slash_and_tilde():
    document = {"a/b": {"c~d": 5}}

    value = read_pointer(document, "/a~1b/c~0d")

    assert value == 5


def test_read_pointer_rejects_index_past_the_end():
    with pytest.raises(KeyError):
        read_pointer({"claims": []}, "/claims/0")


def test_read_pointer_rejects_index_with_leading_zero():
    with pytest.raises(KeyError):
        read_pointer({"claims": ["a", "b"]}, "/claims/01")


def test_read_pointer_rejects_pointer_without_leading_slash():
    with pytest.raises(KeyError):
        read_pointer({"claims": []}, "claims")


def test_read_pointer_rejects_step_into_a_plain_value():
    with pytest.raises(KeyError):
        read_pointer({"a": 1}, "/a/b")


# --- check_ref ---


def test_valid_ref_into_a_snapshot_passes():
    ref = EvidenceRef(source_id="CLM-88213", field_path="/claims/0/fault")

    problem = check_for_app_1004(ref)

    assert problem is None


def test_valid_ref_into_the_application_passes():
    ref = EvidenceRef(source_id="APP-1004", field_path="/disclosures/accidents_5y")

    problem = check_for_app_1004(ref)

    assert problem is None


def test_unknown_source_id_is_reported():
    ref = EvidenceRef(source_id="CLM-00000", field_path="/claims/0")

    problem = check_for_app_1004(ref)

    assert problem == "CLM-00000 /claims/0: unknown source"


def test_record_of_another_applicant_is_reported():
    # CLM-77420 has the same license number as APP-1004 but another birth date.
    ref = EvidenceRef(source_id="CLM-77420", field_path="/claims/0")

    problem = check_for_app_1004(ref)

    assert problem == "CLM-77420 /claims/0: record of another applicant"


def test_another_applications_id_is_reported():
    ref = EvidenceRef(source_id="APP-1001", field_path="/applicant_statement")

    problem = check_for_app_1004(ref)

    assert problem == "APP-1001 /applicant_statement: belongs to another application"


def test_unknown_field_path_is_reported():
    ref = EvidenceRef(source_id="CLM-88213", field_path="/claims/3/fault")

    problem = check_for_app_1004(ref)

    assert problem == "CLM-88213 /claims/3/fault: unknown field"


def test_matching_value_passes():
    ref = EvidenceRef(source_id="APP-1004", field_path="/vehicle/annual_mileage")

    problem = check_for_app_1004(ref, expected_value=12000)

    assert problem is None


def test_value_mismatch_is_reported():
    ref = EvidenceRef(source_id="CLM-88213", field_path="/claims/0/fault")

    problem = check_for_app_1004(ref, expected_value="NF")

    assert (
        problem == "CLM-88213 /claims/0/fault: value does not match (record has 'AF')"
    )


def test_text_values_match_whatever_the_case():
    ref = EvidenceRef(source_id="APP-1004", field_path="/vehicle/make")

    problem = check_for_app_1004(ref, expected_value="HONDA")

    assert problem is None


def test_quote_found_with_different_case_and_spacing_passes():
    ref = EvidenceRef(
        source_id="APP-1004",
        field_path="/applicant_statement",
        quote="had a MINOR scrape\n in a parking lot",
    )

    problem = check_for_app_1004(ref)

    assert problem is None


def test_quote_not_in_the_statement_is_reported():
    ref = EvidenceRef(
        source_id="APP-1004",
        field_path="/applicant_statement",
        quote="I have never had an accident",
    )

    problem = check_for_app_1004(ref)

    assert problem == "APP-1004 /applicant_statement: quote not found"


def test_quote_on_a_number_field_is_reported():
    ref = EvidenceRef(
        source_id="APP-1004", field_path="/vehicle/annual_mileage", quote="12000"
    )

    problem = check_for_app_1004(ref)

    assert "quote not found" in problem


# --- check_refs and evidence_status ---


def test_one_bad_ref_makes_the_claim_unverified():
    refs = [
        EvidenceRef(source_id="CLM-88213", field_path="/claims/0/fault"),
        EvidenceRef(source_id="CLM-00000", field_path="/claims/0"),
    ]

    problems = check_refs(
        refs,
        load_application_raw("APP-1004"),
        make_app_1004_snapshots(),
        make_source_store(),
    )

    assert len(problems) == 1
    assert evidence_status(refs, problems) == EvidenceStatus.UNVERIFIED


def test_all_good_refs_make_the_claim_verified():
    refs = [EvidenceRef(source_id="CLM-88213", field_path="/claims/0/fault")]

    status = evidence_status(refs, [])

    assert status == EvidenceStatus.VERIFIED


def test_no_refs_means_no_evidence_available():
    status = evidence_status([], [])

    assert status == EvidenceStatus.NO_EVIDENCE_AVAILABLE


def test_read_pointer_rejects_a_non_ascii_digit_instead_of_crashing():
    with pytest.raises(KeyError):
        read_pointer({"claims": ["a", "b", "c"]}, "/claims/²")


def test_pointer_with_a_non_ascii_digit_is_an_unknown_field():
    ref = EvidenceRef(source_id="CLM-88213", field_path="/claims/²")

    problem = check_for_app_1004(ref)

    assert problem == "CLM-88213 /claims/²: unknown field"


def test_false_does_not_match_zero():
    assert not values_match(0, False)


def test_true_does_not_match_one():
    assert not values_match(1, True)


def test_false_matches_false():
    assert values_match(False, False)
