import pytest

from src.orchestration.state import StateOwnershipError, write_once

INTAKE_SLOT = {"processability": "FULL", "facts": []}


# ---------- write_once ----------


def test_write_once_empty_slot_takes_the_new_value():
    # LangGraph starts a dict slot as {} and calls the reducer on its first write.
    result = write_once({}, INTAKE_SLOT)

    assert result == INTAKE_SLOT


def test_write_once_same_value_again_keeps_value():
    result = write_once(INTAKE_SLOT, {"processability": "FULL", "facts": []})

    assert result == INTAKE_SLOT


def test_write_once_different_value_raises_state_ownership_error():
    with pytest.raises(StateOwnershipError):
        write_once(INTAKE_SLOT, {"processability": "NONE", "facts": []})
