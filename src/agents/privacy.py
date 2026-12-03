"""Keep personal data away from the model (ADR-0006).

Before a call, every personal value in the prompt is swapped for a stand-in label
such as [NAME_1] or [ZIP_2]; after the call, the labels in the answer are swapped
back. The swap table never leaves Python. A last check refuses to send a prompt
that still holds a personal value.

What it cannot catch: personal details the applicant writes in their own words,
such as another person's name; patterns cannot find those reliably.
"""

import json
import re

from pydantic import BaseModel, JsonValue

from src.config import Effort
from src.llm.client import LLMClient
from src.llm.errors import NonRetryableError
from src.schemas.common import AgentName

# The fields that hold personal values, in the application and the source records,
# and the kind of label each one gets. Dates of tickets and claims are not here:
# without a date of birth they identify no one, and the model needs them to judge
# how recent an event is.
PERSONAL_FIELDS = {
    "first_name": "NAME",
    "last_name": "NAME",
    "full_name": "NAME",
    "date_of_birth": "DOB",
    "license_number": "LICENSE",
    "vin": "VIN",
    "street": "STREET",
    "city": "CITY",
    "zip": "ZIP",
    "garaging_zip": "ZIP",
    "registered_zip": "ZIP",
    "claim_number": "CLAIM",
}

# One letter or digit, in any language ("é" counts, "_" does not). A value is
# never matched next to one, so "Al" is not found inside "Alabama", nor "José"
# inside "Joséphine".
LETTER_OR_DIGIT = r"[^\W_]"

# Personal values that may appear in the applicant's own words, which no field
# lists. Phone numbers and SSNs only refuse a neighbouring digit, so a number
# typed against a word ("tel614-555-0199") is still found and hidden.
PATTERNS = {
    "EMAIL": r"[\w.%+-]+@[\w-]+(?:\.[\w-]+)+",
    "PHONE": r"(?<![0-9])\(?[0-9]{3}\)?[-. ]?[0-9]{3}[-. ][0-9]{4}(?![0-9])",
    "SSN": r"(?<![0-9])[0-9]{3}-[0-9]{2}-[0-9]{4}(?![0-9])",
    # VINs are 17 letters and digits and never use I, O or Q.
    "VIN": r"(?<![A-Za-z0-9])[A-HJ-NPR-Z0-9]{17}(?![A-Za-z0-9])",
}

# One part of a name: letters only, in any language. "Smith-Jones" gives "Smith"
# and "Jones"; "O’Brien" gives "O" (too short, skipped) and "Brien".
NAME_PART = re.compile(r"[^\W\d_]+")

# A label as hide() writes it, for example [NAME_1] or [ZIP_12].
LABEL = re.compile(r"\[[A-Z]+_[0-9]+\]")


def add_value(kinds: dict[str, str], value: str, kind: str) -> None:
    """Add a personal value and its kind, unless it is too short or already known.

    Values are compared ignoring case, because hide() finds a value in any case.
    A one-letter value is skipped: replacing it would wreck ordinary words.
    """
    if len(value) < 2:
        return
    for known in kinds:
        if known.casefold() == value.casefold():
            return
    kinds[value] = kind


def collect_values(document: JsonValue, kinds: dict[str, str]) -> None:
    """Walk a JSON document and add the value of every personal field to kinds."""
    if isinstance(document, list):
        for item in document:
            collect_values(item, kinds)
        return
    if not isinstance(document, dict):
        return
    for key in document:
        value = document[key]
        if key in PERSONAL_FIELDS and isinstance(value, str):
            kind = PERSONAL_FIELDS[key]
            if kind == "NAME":
                # Each part on its own, so a name is caught in any order or format.
                for part in NAME_PART.findall(value):
                    add_value(kinds, part, kind)
            else:
                add_value(kinds, value.strip(), kind)
        else:
            collect_values(value, kinds)


def collect_personal_values(documents: list[JsonValue]) -> dict[str, str]:
    """Return every personal value in the documents, mapped to its kind.

    Args:
        documents: the application and the records the prompt was built from.

    Returns:
        For example {"Reyes": "NAME", "43215": "ZIP"}.
    """
    kinds: dict[str, str] = {}
    for document in documents:
        collect_values(document, kinds)
    return kinds


def personal_pattern(kinds: dict[str, str]) -> re.Pattern[str]:
    """Build one pattern that finds any known value or any personal pattern.

    Known values come first and longest first, so "12 Elm St" is found whole
    before "Elm" could match inside it. Only the known values ignore case.
    """
    alternatives = []
    if kinds:
        escaped = []
        for value in sorted(kinds, key=len, reverse=True):
            escaped.append(re.escape(value))
        values = "|".join(escaped)
        alternatives.append(
            f"(?P<VALUE>(?<!{LETTER_OR_DIGIT})(?i:{values})(?!{LETTER_OR_DIGIT}))"
        )
    for kind in PATTERNS:
        alternatives.append(f"(?P<{kind}>{PATTERNS[kind]})")
    return re.compile("|".join(alternatives))


def kind_of(found: str, kinds: dict[str, str]) -> str:
    """Return the kind of a known value, found in any case.

    Raises:
        ValueError: the text is not a known value; personal_pattern only finds
            known values, so this would be a bug.
    """
    for value in kinds:
        if value.casefold() == found.casefold():
            return kinds[value]
    raise ValueError("matched text is not a known personal value")


def label_kind(label: str) -> str:
    """Return the kind in a label: "[ZIP_2]" gives "ZIP"."""
    return label.strip("[]").rsplit("_", 1)[0]


def label_for(found: str, kind: str, stand_ins: dict[str, str]) -> str:
    """Return the label for this exact text, making a new one the first time.

    Each spelling gets its own label ("Jordan" and "JORDAN" differ), so restore()
    can put back exactly the text that was hidden, which keeps record IDs and
    field paths exact.
    """
    if found in stand_ins:
        return stand_ins[found]
    number = 1
    for label in stand_ins.values():
        if label_kind(label) == kind:
            number = number + 1
    label = f"[{kind}_{number}]"
    stand_ins[found] = label
    return label


def hide(text: str, kinds: dict[str, str], stand_ins: dict[str, str]) -> str:
    """Replace every personal value and pattern in the text with a label.

    One pass over the text, so a label already put in is never searched again
    (a name such as "Vin" cannot break the label [VIN_1]).

    Args:
        text: the prompt.
        kinds: the known personal values, from collect_personal_values.
        stand_ins: filled with each exact text that was hidden and its label.
    """
    pieces = []
    position = 0
    for match in personal_pattern(kinds).finditer(text):
        found = match.group(0)
        kind = match.lastgroup
        if kind is None or kind == "VALUE":
            kind = kind_of(found, kinds)
        pieces.append(text[position : match.start()])
        pieces.append(label_for(found, kind, stand_ins))
        position = match.end()
    pieces.append(text[position:])
    return "".join(pieces)


def value_pattern(value: str) -> re.Pattern[str]:
    """Match one value in any case, but not as part of a longer word or number."""
    return re.compile(
        f"(?<!{LETTER_OR_DIGIT}){re.escape(value)}(?!{LETTER_OR_DIGIT})", re.IGNORECASE
    )


def leftover_problems(text: str, kinds: dict[str, str]) -> list[str]:
    """List every personal value or pattern still in the text, by kind only.

    The labels are taken out first, so a name such as "Vin" is not mistaken for
    the label [VIN_1]. The lines never quote the value, so they are safe to log.
    """
    cleaned = LABEL.sub(" ", text)
    problems = []
    for value in kinds:
        if value_pattern(value).search(cleaned) is not None:
            problems.append(f"{kinds[value]} value still in the prompt")
    for kind in PATTERNS:
        if re.search(PATTERNS[kind], cleaned) is not None:
            problems.append(f"{kind} pattern still in the prompt")
    return problems


def restore[OutputT: BaseModel](output: OutputT, stand_ins: dict[str, str]) -> OutputT:
    """Swap the labels in the model's answer back to the exact text they hid.

    The swap is done on the answer's JSON text, so every field is covered. Each
    value is written the way JSON needs it, so a quote mark cannot break the text.
    """
    text = output.model_dump_json()
    for value in stand_ins:
        # json.dumps adds the surrounding quotes, which the [1:-1] removes.
        escaped = json.dumps(value)[1:-1]
        text = text.replace(stand_ins[value], escaped)
    return type(output).model_validate_json(text)


def ask_privately[OutputT: BaseModel](
    llm: LLMClient,
    agent: AgentName,
    deployment: str,
    effort: Effort,
    system: str,
    user: str,
    output_type: type[OutputT],
    documents: list[JsonValue],
) -> OutputT:
    """Make one LLM call without sending any personal value, and restore the answer.

    The system prompt is the same for every case and holds no personal data, so
    only the user prompt is checked.

    Raises:
        NonRetryableError: "privacy" when a personal value is still in the prompt
            after hiding; a retry would send the same prompt, so it is not retried.
        RetryableError: passed on from the LLM call.
    """
    kinds = collect_personal_values(documents)
    stand_ins: dict[str, str] = {}
    hidden = hide(user, kinds, stand_ins)
    problems = leftover_problems(hidden, kinds)
    if problems:
        raise NonRetryableError("privacy", "; ".join(problems))
    answer = llm.complete(agent, deployment, effort, system, hidden, output_type)
    return restore(answer.output, stand_ins)
