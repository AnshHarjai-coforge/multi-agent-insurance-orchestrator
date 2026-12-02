"""Check that each evidence pointer is real, is this case's and says what is claimed.

This is how the system stops the LLM from inventing evidence (PRD H.3). A check
gives None when the pointer is valid, or one line of text saying what is wrong.
"""

from pydantic import JsonValue

from src.evidence.source_store import SourceStore
from src.schemas.evidence import EvidenceRef, EvidenceStatus


def read_pointer(document: JsonValue, pointer: str) -> JsonValue:
    """Return the value a JSON Pointer (RFC 6901) points at inside a document.

    "/claims/0/fault" means: the "claims" field, its first entry, its "fault" field.
    The empty pointer "" means the whole document.

    Raises:
        KeyError: the pointer does not lead to a value.
    """
    if pointer == "":
        return document
    if not pointer.startswith("/"):
        raise KeyError(pointer)
    value = document
    for raw_part in pointer[1:].split("/"):
        # RFC 6901 writes "/" inside a name as "~1" and "~" as "~0"; "~1" must be
        # undone first, or "~01" would wrongly become "/".
        part = raw_part.replace("~1", "/").replace("~0", "~")
        value = read_step(value, part, pointer)
    return value


def read_step(value: JsonValue, part: str, pointer: str) -> JsonValue:
    """Take one step down a pointer: a field name in an object, or an index in a list.

    Raises:
        KeyError: the step does not lead to a value.
    """
    if isinstance(value, dict):
        if part not in value:
            raise KeyError(pointer)
        return value[part]
    if isinstance(value, list):
        # A list index is plain digits, with no leading zero (RFC 6901). isascii()
        # is needed because isdigit() also accepts characters such as "²", which
        # int() cannot read.
        if not part.isascii() or not part.isdigit():
            raise KeyError(pointer)
        if len(part) > 1 and part.startswith("0"):
            raise KeyError(pointer)
        index = int(part)
        if index >= len(value):
            raise KeyError(pointer)
        return value[index]
    raise KeyError(pointer)


def normalize_text(text: str) -> str:
    """Lower-case the text and squash every run of spaces and newlines to one space.

    Quotes and values are compared this way, so a change in case or line breaks
    does not count as a different text.
    """
    return " ".join(text.split()).casefold()


def values_match(found: JsonValue, expected: JsonValue) -> bool:
    """Say whether a value read from a record matches the value a claim states."""
    if isinstance(found, str) and isinstance(expected, str):
        return normalize_text(found) == normalize_text(expected)
    # Python counts True as 1 and False as 0, so a true/false value only matches
    # another true/false value.
    if isinstance(found, bool) or isinstance(expected, bool):
        return (
            isinstance(found, bool) and isinstance(expected, bool) and found == expected
        )
    return found == expected


def ownership_problem(
    source_id: str,
    application_raw: dict[str, JsonValue],
    source_snapshots: dict[str, JsonValue],
    store: SourceStore,
) -> str | None:
    """Say why a cited record is not this case's, or None if it is."""
    if source_id == application_raw["application_id"]:
        return None
    # Application IDs all start with "APP-"; any other one is someone else's.
    if source_id.startswith("APP-"):
        return "belongs to another application"
    if source_id in source_snapshots:
        return None
    if store.has_record(source_id):
        return "record of another applicant"
    return "unknown source"


def check_ref(
    ref: EvidenceRef,
    application_raw: dict[str, JsonValue],
    source_snapshots: dict[str, JsonValue],
    store: SourceStore,
    expected_value: JsonValue = None,
) -> str | None:
    """Check one evidence pointer; return None if valid, or one line saying why not.

    The checks run in order and stop at the first failure: the record belongs to
    this case, the field exists, the value matches (only when expected_value is
    given) and the quote appears in the field (only when the pointer has a quote).
    """
    label = f"{ref.source_id} {ref.field_path}"
    problem = ownership_problem(ref.source_id, application_raw, source_snapshots, store)
    if problem is not None:
        return f"{label}: {problem}"
    if ref.source_id == application_raw["application_id"]:
        document: JsonValue = application_raw
    else:
        document = source_snapshots[ref.source_id]
    try:
        value = read_pointer(document, ref.field_path)
    except KeyError:
        return f"{label}: unknown field"
    if expected_value is not None and not values_match(value, expected_value):
        return f"{label}: value does not match (record has {value!r})"
    if ref.quote is not None:
        if not isinstance(value, str):
            return f"{label}: quote not found (the field is not text)"
        if normalize_text(ref.quote) not in normalize_text(value):
            return f"{label}: quote not found"
    return None


def check_refs(
    refs: list[EvidenceRef],
    application_raw: dict[str, JsonValue],
    source_snapshots: dict[str, JsonValue],
    store: SourceStore,
) -> list[str]:
    """Check every pointer of one claim and return all the problems found."""
    problems = []
    for ref in refs:
        problem = check_ref(ref, application_raw, source_snapshots, store)
        if problem is not None:
            problems.append(problem)
    return problems


def evidence_status(refs: list[EvidenceRef], problems: list[str]) -> EvidenceStatus:
    """Decide a claim's evidence status from its pointers and their problems.

    One bad pointer makes the whole claim unverified, which is the safer choice.
    """
    if not refs:
        return EvidenceStatus.NO_EVIDENCE_AVAILABLE
    if problems:
        return EvidenceStatus.UNVERIFIED
    return EvidenceStatus.VERIFIED
