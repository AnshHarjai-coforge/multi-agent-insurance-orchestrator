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

# Personal values that may appear in the applicant's own words, which no field
# lists. Each pattern refuses to start or end inside a longer number or word.
PATTERNS = {
    "EMAIL": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"),
    "PHONE": re.compile(
        r"(?<![0-9])\(?[0-9]{3}\)?[-. ]?[0-9]{3}[-. ][0-9]{4}(?![0-9])"
    ),
    "SSN": re.compile(r"(?<![0-9])[0-9]{3}-[0-9]{2}-[0-9]{4}(?![0-9])"),
    # VINs are 17 letters and digits and never use I, O or Q.
    "VIN": re.compile(r"(?<![A-Za-z0-9])[A-HJ-NPR-Z0-9]{17}(?![A-Za-z0-9])"),
}

# One word of a name; "REYES, JORDAN" gives "REYES" and "JORDAN".
NAME_WORD = re.compile(r"[A-Za-z][A-Za-z'-]*")


def add_value(kinds: dict[str, str], value: str, kind: str) -> None:
    """Add a personal value and its kind, unless it is too short or already known.

    Values are compared ignoring case, so "Jordan" and "JORDAN" share one label.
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
                # Each word on its own, so a name is caught in any order or format.
                for word in NAME_WORD.findall(value):
                    add_value(kinds, word, kind)
            else:
                add_value(kinds, value.strip(), kind)
        else:
            collect_values(value, kinds)


def build_stand_ins(documents: list[JsonValue], prompt: str) -> dict[str, str]:
    """Return a label for every personal value in the documents and the prompt.

    Args:
        documents: the application and the records the prompt was built from.
        prompt: the prompt itself, searched for emails, phone numbers, SSNs and
            VINs that no field lists, for example in the applicant's statement.

    Returns:
        Each real value mapped to its label, numbered within each kind, for
        example {"Reyes": "[NAME_1]", "43215": "[ZIP_1]"}.
    """
    kinds: dict[str, str] = {}
    for document in documents:
        collect_values(document, kinds)
    for kind in PATTERNS:
        for match in PATTERNS[kind].finditer(prompt):
            add_value(kinds, match.group(0), kind)
    counts: dict[str, int] = {}
    stand_ins: dict[str, str] = {}
    for value in kinds:
        kind = kinds[value]
        if kind not in counts:
            counts[kind] = 0
        counts[kind] = counts[kind] + 1
        stand_ins[value] = f"[{kind}_{counts[kind]}]"
    return stand_ins


def value_pattern(value: str) -> re.Pattern[str]:
    """Match a value in any case, but not as part of a longer word or number.

    So the ZIP 43215 is found in "TER-43215" but not in "143215".
    """
    return re.compile(
        r"(?<![A-Za-z0-9])" + re.escape(value) + r"(?![A-Za-z0-9])", re.IGNORECASE
    )


def hide(text: str, stand_ins: dict[str, str]) -> str:
    """Replace every personal value in the text with its label.

    Longer values go first, so a street such as "12 Elm St" is replaced whole
    before a name such as "Elm" could break it up.
    """
    for value in sorted(stand_ins, key=len, reverse=True):
        text = value_pattern(value).sub(stand_ins[value], text)
    return text


def label_kind(label: str) -> str:
    """Return the kind in a label: "[ZIP_2]" gives "ZIP"."""
    return label.strip("[]").rsplit("_", 1)[0]


def leftover_problems(text: str, stand_ins: dict[str, str]) -> list[str]:
    """List every personal value or pattern still in the text, by kind only.

    The lines never quote the value itself, so they are safe to log.
    """
    problems = []
    for value in stand_ins:
        if value_pattern(value).search(text) is not None:
            problems.append(f"{label_kind(stand_ins[value])} value still in the prompt")
    for kind in PATTERNS:
        if PATTERNS[kind].search(text) is not None:
            problems.append(f"{kind} pattern still in the prompt")
    return problems


def restore[OutputT: BaseModel](output: OutputT, stand_ins: dict[str, str]) -> OutputT:
    """Swap the labels in the model's answer back to the real values.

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
    stand_ins = build_stand_ins(documents, user)
    hidden = hide(user, stand_ins)
    problems = leftover_problems(hidden, stand_ins)
    if problems:
        raise NonRetryableError("privacy", "; ".join(problems))
    answer = llm.complete(agent, deployment, effort, system, hidden, output_type)
    return restore(answer.output, stand_ins)
