"""The New Case page: choose an application, check it, run it live (PRD L).

It covers FR-1 to FR-3 and the demo failure controls of FR-13.

The run is synchronous: the page waits while the case runs, and the recorder's
listener redraws the pipeline strip and the event feed after every event (R9).
"""

import json

import streamlit as st
from pydantic import JsonValue
from streamlit.delta_generator import DeltaGenerator
from streamlit.navigation.page import StreamlitPage
from streamlit.runtime.scriptrunner import RerunException, StopException

from src.config import Settings
from src.schemas.common import AgentName
from src.schemas.trace import CaseEvent
from src.service.build import Components, build_llm, choose_fault_plan, utc_now
from src.service.case_service import (
    SpendingCapError,
    get_case,
    get_case_events,
    list_scenarios,
    scenario_application,
    submit_case,
    validate_application_payload,
)
from src.ui.widgets import (
    decision_parts,
    event_lines,
    show_outcome_banner,
    show_strip,
)

SOURCES = ["Scenario", "Upload a file", "Paste JSON"]

# Session-state key, present when a finished case has passed on a held rerun.
DROP_RUN_CLICK = "drop_run_click"


def show_new_case(
    settings: Settings, components: Components, case_detail: StreamlitPage
) -> None:
    """Show the New Case page.

    Args:
        settings: the LLM mode, the data folder and the attempts per agent.
        components: the case store, records and policy the run uses.
        case_detail: the Case Detail page, which the outcome banner links to.
    """
    st.title("New Case")
    # Taken before any early return, so it is always gone after one run.
    drop_run_click = take_drop_run_click()
    source = st.radio("Application", SOURCES, horizontal=True)
    scenario_id = None
    if source == "Scenario":
        scenario_id = choose_scenario(settings)
        payload = None
        if scenario_id is not None:
            payload = scenario_application(settings.synthetic_data_dir, scenario_id)
    elif source == "Upload a file":
        payload = read_upload()
    else:
        payload = read_pasted()
    if payload is None:
        return
    with st.expander("Application JSON"):
        st.json(payload, expanded=False)
    problems = validate_application_payload(payload)
    show_problems(problems)
    fault_flag = run_options(settings)
    reason = why_not_runnable(settings, problems, scenario_id)
    if reason is not None:
        st.caption(reason)
    clicked = st.button("Run", type="primary", disabled=reason is not None)
    if clicked and not drop_run_click:
        run_case(settings, components, payload, scenario_id, fault_flag)
    if "last_case_id" in st.session_state:
        show_last_case(components, st.session_state["last_case_id"], case_detail)


def take_drop_run_click() -> bool:
    """Say whether this run must ignore a Run click, and clear that note.

    A rerun asked for during a live case is held until the case is saved
    (LiveProgress). If the user clicked Run again meanwhile, that rerun replays
    the click, which would start a second billed case. So run_case notes it,
    and the next run of this page ignores Run once.
    """
    if DROP_RUN_CLICK not in st.session_state:
        return False
    del st.session_state[DROP_RUN_CLICK]
    return True


def choose_scenario(settings: Settings) -> str | None:
    """Show the scenario cards; return the chosen scenario's ID, or None yet."""
    chosen = None
    if "scenario_id" in st.session_state:
        chosen = st.session_state["scenario_id"]
    with st.expander("Scenarios", expanded=chosen is None):
        columns = st.columns(3)
        scenarios = list_scenarios(settings.synthetic_data_dir)
        for index in range(len(scenarios)):
            scenario = scenarios[index]
            with columns[index % 3], st.container(border=True):
                st.markdown(f"**{scenario.scenario_id} · {scenario.title}**")
                st.caption(scenario.demonstrates)
                st.markdown(f"Expected: **{scenario.expected.outcome}**")
                if st.button(f"Use {scenario.scenario_id}"):
                    chosen = scenario.scenario_id
                    st.session_state["scenario_id"] = chosen
    if chosen is not None:
        st.markdown(f"Chosen scenario: **{chosen}**")
    return chosen


def read_upload() -> dict[str, JsonValue] | None:
    """Read an uploaded JSON file; None until one is uploaded or if it is unusable."""
    upload = st.file_uploader("Application JSON file", type=["json"])
    if upload is None:
        return None
    # utf-8-sig drops the byte order mark many Windows editors write first,
    # which JSON does not allow.
    return parse_application(upload.getvalue().decode("utf-8-sig", errors="replace"))


def read_pasted() -> dict[str, JsonValue] | None:
    """Read pasted JSON; None until something is pasted or if it is unusable."""
    text = st.text_area("Application JSON", height=240)
    if not text.strip():
        return None
    return parse_application(text)


def parse_application(text: str) -> dict[str, JsonValue] | None:
    """Parse JSON text into an application object, or say why it cannot be one."""
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as error:
        st.error(f"This is not valid JSON: {error}")
        return None
    if not isinstance(payload, dict):
        st.error("The JSON must be one object, the application.")
        return None
    return payload


def show_problems(problems: list[str]) -> None:
    """Show the structure check: valid, or a table of problems by field path (FR-2)."""
    if not problems:
        st.markdown(":green-badge[valid] The application's structure is valid.")
        return
    st.error(f"The structure has {len(problems)} problems; fix them to run the case.")
    paths = []
    messages = []
    for problem in problems:
        # Each line is "application: <path>: <message>".
        parts = problem.split(": ", 2)
        paths.append("/" + parts[1])
        messages.append(parts[2])
    st.dataframe(
        {"field path": paths, "problem": messages},
        hide_index=True,
        alt="Structure problems by field path",
    )


def run_options(settings: Settings) -> str | None:
    """Show the LLM mode and the demo failure controls (FR-13); return a fault flag.

    The flag has the --fault format of scripts/run_case.py: None keeps the
    scenario's own plan, "none" turns faults off, "risk_scoring:2" makes the
    agent's first two calls time out.
    """
    with st.expander("Run options"):
        if settings.llm_mode == "fake":
            st.markdown(":blue-badge[Offline replay] recorded answers, no cost")
        else:
            st.markdown(":orange-badge[Foundry, live] every case costs money")
        st.markdown(
            "**Demo failure controls**: simulated timeouts; "
            "the application data is not changed."
        )
        choice = st.radio(
            "Failures",
            ["The scenario's own plan", "No failures", "Make an agent time out"],
        )
        if choice == "The scenario's own plan":
            return None
        if choice == "No failures":
            return "none"
        agent = st.selectbox("Agent", list(AgentName))
        timeouts = st.number_input("Timeouts", 1, settings.max_attempts, 1)
        return f"{agent}:{timeouts}"


def why_not_runnable(
    settings: Settings, problems: list[str], scenario_id: str | None
) -> str | None:
    """Return why the case cannot run yet, or None when it can."""
    if problems:
        return "Fix the problems above first."
    if settings.llm_mode == "fake" and scenario_id is None:
        return (
            "Offline replay needs a scenario: only scenarios have recorded answers. "
            "Start the app with LLM_MODE=foundry to run your own application."
        )
    return None


def run_case(
    settings: Settings,
    components: Components,
    payload: dict[str, JsonValue],
    scenario_id: str | None,
    fault_flag: str | None,
) -> None:
    """Run the case, redrawing the strip and the feed after every event."""
    try:
        plan = choose_fault_plan(settings.synthetic_data_dir, scenario_id, fault_flag)
        llm = build_llm(settings, scenario_id, plan)
    except (ValueError, FileNotFoundError) as error:
        st.error(f"The case cannot start: {error}")
        return
    application_id = str(payload["application_id"])
    progress = LiveProgress(
        st.empty(), st.empty(), settings.max_attempts, application_id
    )
    try:
        record = submit_case(
            payload, scenario_id, llm, components, settings, utc_now, progress.hear
        )
    except (SpendingCapError, ValueError) as error:
        st.error(str(error))
        return
    st.session_state["last_case_id"] = record.case_id
    if progress.signal is not None:
        if isinstance(progress.signal, RerunException):
            # The rerun may carry a Run click made during the case.
            st.session_state[DROP_RUN_CLICK] = True
        # The case is saved, so now Streamlit may stop or rerun as it asked.
        raise progress.signal
    # The finished case's feed is shown under its outcome banner instead.
    progress.feed.empty()
    with progress.strip.container():
        show_strip(
            progress.events,
            True,
            settings.max_attempts,
            application_id,
            decision_parts(record.final_state),
        )


class LiveProgress:
    """A running case's events, redrawn as the strip and the feed after each one.

    Streamlit stops a script when the page reloads, the tab closes or the user
    clicks during the run: it raises StopException or RerunException at the
    script's next drawing call, which during a run is this redraw. Reaching the
    graph, that signal would end the case unsaved after its model calls were
    billed. So the signal is kept here, drawing stops, and run_case raises it
    again once the case is saved.
    """

    def __init__(
        self,
        strip: DeltaGenerator,
        feed: DeltaGenerator,
        max_attempts: int,
        application_id: str,
    ) -> None:
        """Keep where to draw, and what the strip needs besides the events."""
        self.strip = strip
        self.feed = feed
        self.max_attempts = max_attempts
        self.application_id = application_id
        self.events: list[CaseEvent] = []
        # The stop or rerun Streamlit asked for during the run; None if none.
        self.signal: StopException | RerunException | None = None

    def hear(self, event: CaseEvent) -> None:
        """Keep a new event and redraw (the recorder's listener).

        After Streamlit has asked to stop, events are still kept but not drawn.
        """
        self.events.append(event)
        if self.signal is not None:
            return
        try:
            with self.strip.container():
                show_strip(
                    self.events, False, self.max_attempts, self.application_id, []
                )
            with self.feed.container():
                st.code(event_lines(self.events), language=None)
        except (StopException, RerunException) as signal:
            self.signal = signal


def show_last_case(
    components: Components, case_id: str, case_detail: StreamlitPage
) -> None:
    """Show the last case's outcome banner and a link to it in Case Detail."""
    record = get_case(components.store, case_id)
    outcome_and_reasons = decision_parts(record.final_state)
    if not outcome_and_reasons:
        st.warning(f"Case {case_id} did not finish.")
        return
    show_outcome_banner(outcome_and_reasons[0], [outcome_and_reasons[1]])
    with st.expander("Event feed"):
        st.code(event_lines(get_case_events(components.store, case_id)), language=None)
    st.page_link(
        case_detail,
        label=f"Open {case_id} in Case Detail",
        query_params={"case": case_id},
    )
