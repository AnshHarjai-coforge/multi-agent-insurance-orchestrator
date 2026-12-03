from src.agents.privacy import (
    ask_privately,
    build_stand_ins,
    hide,
    leftover_problems,
    restore,
)
from src.llm.fake import FakeLLMClient
from src.schemas.common import AgentName
from tests.helpers import PromptCapturingClient, SampleOutput

# ---------- build_stand_ins: personal fields in documents ----------


def test_build_stand_ins_labels_a_personal_field():
    documents = [{"applicant": {"last_name": "Reyes"}}]

    stand_ins = build_stand_ins(documents, "")

    assert stand_ins == {"Reyes": "[NAME_1]"}


def test_build_stand_ins_gives_one_label_per_name_whatever_its_case():
    documents = [
        {"first_name": "Jordan", "last_name": "Reyes"},
        {"full_name": "REYES, JORDAN"},
    ]

    stand_ins = build_stand_ins(documents, "")

    assert stand_ins == {"Jordan": "[NAME_1]", "Reyes": "[NAME_2]"}


def test_build_stand_ins_numbers_labels_within_each_kind():
    documents = [
        {"zip": "43215", "vin": "1HGCV1F37LA012345", "registered_zip": "44105"}
    ]

    stand_ins = build_stand_ins(documents, "")

    assert stand_ins == {
        "43215": "[ZIP_1]",
        "1HGCV1F37LA012345": "[VIN_1]",
        "44105": "[ZIP_2]",
    }


def test_build_stand_ins_finds_values_inside_lists():
    documents = [{"claims": [{"claim_number": "C-5521"}]}]

    stand_ins = build_stand_ins(documents, "")

    assert stand_ins == {"C-5521": "[CLAIM_1]"}


def test_build_stand_ins_skips_missing_values():
    documents = [{"last_name": None, "date_of_birth": None}]

    stand_ins = build_stand_ins(documents, "")

    assert stand_ins == {}


def test_build_stand_ins_skips_one_letter_values():
    documents = [{"first_name": "J"}]

    stand_ins = build_stand_ins(documents, "")

    assert stand_ins == {}


# ---------- build_stand_ins: patterns in the prompt ----------


def test_build_stand_ins_labels_an_email_in_the_prompt():
    stand_ins = build_stand_ins([], "write to jo.reyes@example.com please")

    assert stand_ins == {"jo.reyes@example.com": "[EMAIL_1]"}


def test_build_stand_ins_labels_a_phone_number_in_the_prompt():
    stand_ins = build_stand_ins([], "call me on 614-555-0142 after six")

    assert stand_ins == {"614-555-0142": "[PHONE_1]"}


def test_build_stand_ins_labels_a_social_security_number_in_the_prompt():
    stand_ins = build_stand_ins([], "my number is 123-45-6789")

    assert stand_ins == {"123-45-6789": "[SSN_1]"}


def test_build_stand_ins_labels_an_unknown_vin_in_the_prompt():
    stand_ins = build_stand_ins([], "my other car is 1FTEW1E54LF312345")

    assert stand_ins == {"1FTEW1E54LF312345": "[VIN_1]"}


def test_build_stand_ins_leaves_dates_alone():
    stand_ins = build_stand_ins([], "the claim on 2025-09-14 paid 6840")

    assert stand_ins == {}


# ---------- hide ----------


def test_hide_replaces_the_value_whatever_its_case():
    text = hide("Jordan and JORDAN", {"Jordan": "[NAME_1]"})

    assert text == "[NAME_1] and [NAME_1]"


def test_hide_replaces_a_value_inside_a_record_id():
    text = hide("MVR-OH-RE447192", {"RE447192": "[LICENSE_1]"})

    assert text == "MVR-OH-[LICENSE_1]"


def test_hide_leaves_a_longer_word_alone():
    text = hide("Alabama", {"Al": "[NAME_1]"})

    assert text == "Alabama"


def test_hide_replaces_longer_values_first():
    stand_ins = {"Elm": "[NAME_1]", "12 Elm St": "[STREET_1]"}

    text = hide("lives at 12 Elm St", stand_ins)

    assert text == "lives at [STREET_1]"


# ---------- leftover_problems ----------


def test_leftover_problems_clean_text_has_none():
    problems = leftover_problems("[NAME_1] drives", {"Jordan": "[NAME_1]"})

    assert problems == []


def test_leftover_problems_names_the_kind_not_the_value():
    problems = leftover_problems("Jordan drives", {"Jordan": "[NAME_1]"})

    assert problems == ["a NAME value is still in the prompt"]


def test_leftover_problems_finds_an_unlabelled_pattern():
    problems = leftover_problems("mail jo@example.com", {})

    assert problems == ["an EMAIL pattern is still in the prompt"]


# ---------- restore ----------


def test_restore_puts_the_real_values_back():
    output = SampleOutput(summary="[NAME_1] drives to work", flagged=False)

    restored = restore(output, {"Jordan": "[NAME_1]"})

    assert restored.summary == "Jordan drives to work"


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
