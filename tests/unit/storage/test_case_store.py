import sqlite3

import pytest

from src.storage.case_store import CaseStore
from tests.helpers import make_case_record, make_succeeded_event

FINAL_STATE = {"application_raw": {"application_id": "APP-1001"}, "intake": {}}


def _store(tmp_path):
    """Return a case store on a fresh file inside the test's own folder."""
    return CaseStore(tmp_path / "underwriting.sqlite")


def _seqs(events):
    """Return the seq numbers of a list of events, in list order."""
    seqs = []
    for event in events:
        seqs.append(event.seq)
    return seqs


# ---------- cases ----------


def test_case_store_load_case_returns_the_created_case(tmp_path):
    store = _store(tmp_path)
    store.create_case(make_case_record("C-1"))

    loaded = store.load_case("C-1")

    assert loaded == make_case_record("C-1")


def test_case_store_new_case_has_no_final_state(tmp_path):
    store = _store(tmp_path)
    store.create_case(make_case_record("C-1"))

    loaded = store.load_case("C-1")

    assert loaded.final_state is None


def test_case_store_saved_final_state_is_returned_by_load_case(tmp_path):
    store = _store(tmp_path)
    store.create_case(make_case_record("C-1"))

    store.save_final_state("C-1", FINAL_STATE)

    assert store.load_case("C-1").final_state == FINAL_STATE


def test_case_store_load_unknown_case_raises_key_error(tmp_path):
    store = _store(tmp_path)

    with pytest.raises(KeyError):
        store.load_case("C-404")


def test_case_store_creating_the_same_case_twice_raises_integrity_error(tmp_path):
    store = _store(tmp_path)
    store.create_case(make_case_record("C-1"))

    with pytest.raises(sqlite3.IntegrityError):
        store.create_case(make_case_record("C-1"))


def test_case_store_creates_a_missing_parent_folder(tmp_path):
    store = CaseStore(tmp_path / "runtime" / "underwriting.sqlite")

    store.create_case(make_case_record("C-1"))

    assert store.load_case("C-1").case_id == "C-1"


def test_case_store_reopened_file_keeps_its_cases(tmp_path):
    _store(tmp_path).create_case(make_case_record("C-1"))

    reopened = _store(tmp_path)

    assert reopened.load_case("C-1").case_id == "C-1"


# ---------- events ----------


def test_case_store_load_events_returns_events_in_seq_order(tmp_path):
    store = _store(tmp_path)
    store.create_case(make_case_record("C-1"))
    store.append_event(make_succeeded_event("C-1", seq=2))
    store.append_event(make_succeeded_event("C-1", seq=1))

    events = store.load_events("C-1")

    assert _seqs(events) == [1, 2]


def test_case_store_load_events_returns_only_that_cases_events(tmp_path):
    store = _store(tmp_path)
    store.create_case(make_case_record("C-1"))
    store.create_case(make_case_record("C-2"))
    store.append_event(make_succeeded_event("C-1", seq=1))
    store.append_event(make_succeeded_event("C-2", seq=1))

    events = store.load_events("C-1")

    assert events == [make_succeeded_event("C-1", seq=1)]


def test_case_store_event_payload_keeps_letters_in_any_language(tmp_path):
    store = _store(tmp_path)
    store.create_case(make_case_record("C-1"))
    event = make_succeeded_event("C-1")
    event.payload["produced"] = {"summary": "José's statement"}

    store.append_event(event)

    assert store.load_events("C-1")[0].payload["produced"] == {
        "summary": "José's statement"
    }


def test_case_store_event_with_a_used_seq_raises_integrity_error(tmp_path):
    store = _store(tmp_path)
    store.create_case(make_case_record("C-1"))
    store.append_event(make_succeeded_event("C-1", seq=1))

    with pytest.raises(sqlite3.IntegrityError):
        store.append_event(make_succeeded_event("C-1", seq=1))


def test_case_store_event_for_an_unknown_case_raises_integrity_error(tmp_path):
    store = _store(tmp_path)

    with pytest.raises(sqlite3.IntegrityError):
        store.append_event(make_succeeded_event("C-NOPE", seq=1))


def test_case_store_load_events_of_a_case_with_none_is_empty(tmp_path):
    store = _store(tmp_path)
    store.create_case(make_case_record("C-1"))

    events = store.load_events("C-1")

    assert events == []


# ---------- live spend ----------


def test_case_store_live_spend_adds_up_the_cost_of_foundry_calls(tmp_path):
    store = _store(tmp_path)
    store.create_case(make_case_record("C-1", llm_mode="foundry"))
    store.append_event(make_succeeded_event("C-1", seq=1, cost_usd=0.25))
    store.append_event(make_succeeded_event("C-1", seq=2, cost_usd=0.5))

    spend = store.live_spend_usd()

    assert spend == pytest.approx(0.75)


def test_case_store_live_spend_leaves_out_fake_cases(tmp_path):
    store = _store(tmp_path)
    store.create_case(make_case_record("C-1", llm_mode="fake"))
    store.append_event(make_succeeded_event("C-1", seq=1, cost_usd=0.25))

    spend = store.live_spend_usd()

    assert spend == 0.0


def test_case_store_live_spend_skips_calls_with_unknown_cost(tmp_path):
    store = _store(tmp_path)
    store.create_case(make_case_record("C-1", llm_mode="foundry"))
    store.append_event(make_succeeded_event("C-1", seq=1, cost_usd=None))
    store.append_event(make_succeeded_event("C-1", seq=2, cost_usd=0.5))

    spend = store.live_spend_usd()

    assert spend == pytest.approx(0.5)


def test_case_store_live_spend_of_an_empty_store_is_zero(tmp_path):
    store = _store(tmp_path)

    spend = store.live_spend_usd()

    assert spend == 0.0
