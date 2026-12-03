from src.agents.privacy import (
    ask_privately,
    collect_personal_values,
    hide,
    leftover_problems,
    restore,
)
from src.llm.fake import FakeLLMClient
from src.schemas.common import AgentName
from tests.helpers import PromptCapturingClient, SampleOutput

VIN = "1HGCV1F37LA012345"

# ---------- collect_personal_values ----------


def test_collect_personal_values_finds_a_personal_field():
    documents = [{"applicant": {"last_name": "Reyes"}}]

    kinds = collect_personal_values(documents)

    assert kinds == {"Reyes": "NAME"}


def test_collect_personal_values_keeps_one_entry_per_name_whatever_its_case():
    documents = [
        {"first_name": "Jordan", "last_name": "Reyes"},
        {"full_name": "REYES, JORDAN"},
    ]

    kinds = collect_personal_values(documents)

    assert kinds == {"Jordan": "NAME", "Reyes": "NAME"}


def test_collect_personal_values_finds_values_inside_lists():
    documents = [{"claims": [{"claim_number": "C-5521"}]}]

    kinds = collect_personal_values(documents)

    assert kinds == {"C-5521": "CLAIM"}


def test_collect_personal_values_skips_missing_values():
    documents = [{"last_name": None, "date_of_birth": None}]

    kinds = collect_personal_values(documents)

    assert kinds == {}


def test_collect_personal_values_skips_one_letter_values():
    documents = [{"first_name": "J"}]

    kinds = collect_personal_values(documents)

    assert kinds == {}


def test_collect_personal_values_splits_a_hyphenated_name():
    documents = [{"last_name": "Smith-Jones"}]

    kinds = collect_personal_values(documents)

    assert kinds == {"Smith": "NAME", "Jones": "NAME"}


def test_collect_personal_values_keeps_accented_names_whole():
    documents = [{"first_name": "José", "last_name": "Núñez"}]

    kinds = collect_personal_values(documents)

    assert kinds == {"José": "NAME", "Núñez": "NAME"}


def test_collect_personal_values_splits_a_name_at_a_curly_apostrophe():
    documents = [{"last_name": "O’Brien"}]

    kinds = collect_personal_values(documents)

    assert kinds == {"Brien": "NAME"}


# ---------- hide: known values ----------


def test_hide_gives_each_spelling_its_own_label():
    stand_ins = {}

    text = hide("Jordan and JORDAN", {"Jordan": "NAME"}, stand_ins)

    assert text == "[NAME_1] and [NAME_2]"


def test_hide_gives_the_same_spelling_the_same_label():
    stand_ins = {}

    text = hide("Jordan met Jordan", {"Jordan": "NAME"}, stand_ins)

    assert text == "[NAME_1] met [NAME_1]"


def test_hide_records_the_exact_text_behind_each_label():
    stand_ins = {}

    hide("Jordan and JORDAN", {"Jordan": "NAME"}, stand_ins)

    assert stand_ins == {"Jordan": "[NAME_1]", "JORDAN": "[NAME_2]"}


def test_hide_replaces_a_value_inside_a_record_id():
    stand_ins = {}

    text = hide("MVR-OH-RE447192", {"RE447192": "LICENSE"}, stand_ins)

    assert text == "MVR-OH-[LICENSE_1]"


def test_hide_leaves_a_longer_word_alone():
    stand_ins = {}

    text = hide("Alabama", {"Al": "NAME"}, stand_ins)

    assert text == "Alabama"


def test_hide_leaves_a_longer_accented_word_alone():
    stand_ins = {}

    text = hide("Joséphine", {"José": "NAME"}, stand_ins)

    assert text == "Joséphine"


def test_hide_replaces_longer_values_first():
    stand_ins = {}
    kinds = {"Elm": "NAME", "12 Elm St": "STREET"}

    text = hide("lives at 12 Elm St", kinds, stand_ins)

    assert text == "lives at [STREET_1]"


def test_hide_never_replaces_text_inside_a_label_it_inserted():
    stand_ins = {}
    kinds = {"Vin": "NAME", VIN: "VIN"}

    text = hide(f"VEH-{VIN}", kinds, stand_ins)

    assert text == "VEH-[VIN_1]"


# ---------- hide: patterns in free text ----------


def test_hide_replaces_an_email():
    stand_ins = {}

    text = hide("write to jo.reyes@example.com please", {}, stand_ins)

    assert text == "write to [EMAIL_1] please"


def test_hide_replaces_a_phone_number():
    stand_ins = {}

    text = hide("call me on 614-555-0142 after six", {}, stand_ins)

    assert text == "call me on [PHONE_1] after six"


def test_hide_replaces_a_phone_number_written_against_a_word():
    stand_ins = {}

    text = hide("call me at tel614-555-0199", {}, stand_ins)

    assert text == "call me at tel[PHONE_1]"


def test_hide_replaces_a_social_security_number():
    stand_ins = {}

    text = hide("my number is 123-45-6789", {}, stand_ins)

    assert text == "my number is [SSN_1]"


def test_hide_replaces_an_unknown_vin():
    stand_ins = {}

    text = hide("my other car is 1FTEW1E54LF312345", {}, stand_ins)

    assert text == "my other car is [VIN_1]"


def test_hide_leaves_dates_and_amounts_alone():
    stand_ins = {}

    text = hide("the claim on 2025-09-14 paid 6840", {}, stand_ins)

    assert text == "the claim on 2025-09-14 paid 6840"


# ---------- leftover_problems ----------


def test_leftover_problems_clean_text_has_none():
    problems = leftover_problems("[NAME_1] drives", {"Jordan": "NAME"})

    assert problems == []


def test_leftover_problems_names_the_kind_not_the_value():
    problems = leftover_problems("Jordan drives", {"Jordan": "NAME"})

    assert problems == ["NAME value still in the prompt"]


def test_leftover_problems_finds_an_unlabelled_pattern():
    problems = leftover_problems("mail jo@example.com", {})

    assert problems == ["EMAIL pattern still in the prompt"]


def test_leftover_problems_ignores_the_labels_themselves():
    problems = leftover_problems("[VIN_1] and [NAME_1]", {"Vin": "NAME"})

    assert problems == []


# ---------- restore ----------


def test_restore_puts_the_real_values_back():
    output = SampleOutput(summary="[NAME_1] drives to work", flagged=False)

    restored = restore(output, {"Jordan": "[NAME_1]"})

    assert restored.summary == "Jordan drives to work"


def test_restore_puts_back_the_exact_spelling_of_each_label():
    output = SampleOutput(summary="MVR-[NAME_2]-[LICENSE_1]", flagged=False)
    stand_ins = {"Oh": "[NAME_1]", "OH": "[NAME_2]", "RE447192": "[LICENSE_1]"}

    restored = restore(output, stand_ins)

    assert restored.summary == "MVR-OH-RE447192"


def test_restore_tells_label_1_from_label_10():
    output = SampleOutput(summary="[NAME_10] and [NAME_1]", flagged=False)

    restored = restore(output, {"Ann": "[NAME_1]", "Bo": "[NAME_10]"})

    assert restored.summary == "Bo and Ann"


def test_restore_keeps_a_value_with_a_double_quote_intact():
    output = SampleOutput(summary="[NAME_1]", flagged=False)

    restored = restore(output, {'O"Brien': "[NAME_1]"})

    assert restored.summary == 'O"Brien'


# ---------- ask_privately ----------


def _ask(answer, user, documents):
    """Ask through a prompt-capturing fake client; return the client and output."""
    client = PromptCapturingClient(FakeLLMClient({AgentName.INTAKE: answer}))
    output = ask_privately(
        client,
        AgentName.INTAKE,
        "claude-sonnet-5",
        "low",
        "You are the intake reader.",
        user,
        SampleOutput,
        documents,
    )
    return client, output


def test_ask_privately_sends_labels_instead_of_values():
    answer = {"summary": "[NAME_1] drives", "flagged": False}

    client, _ = _ask(answer, "Jordan drives", [{"first_name": "Jordan"}])

    assert client.user_prompts == ["[NAME_1] drives"]


def test_ask_privately_returns_the_answer_with_real_values():
    answer = {"summary": "[NAME_1] drives", "flagged": False}

    _, output = _ask(answer, "Jordan drives", [{"first_name": "Jordan"}])

    assert output.summary == "Jordan drives"


def test_ask_privately_restores_a_record_id_that_holds_a_name_spelled_otherwise():
    # The surname "Oh" also matches the state code in the MVR record ID.
    answer = {"summary": "MVR-[NAME_1]-[LICENSE_1]", "flagged": False}
    documents = [{"last_name": "Oh", "license_number": "RE447192"}]

    _, output = _ask(answer, "MVR-OH-RE447192 belongs to Oh", documents)

    assert output.summary == "MVR-OH-RE447192"


def test_ask_privately_hides_a_phone_number_written_against_a_word():
    answer = {"summary": "Gave a phone number.", "flagged": False}

    client, _ = _ask(answer, "call me at tel614-555-0199", [])

    assert client.user_prompts == ["call me at tel[PHONE_1]"]
