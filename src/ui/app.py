"""The Streamlit app: three pages over the case service (PRD L).

Started by scripts/run_app.py, which runs `streamlit run src/ui/app.py`.
Streamlit runs this whole file again on every click, so main() must be cheap.
"""

import functools

import streamlit as st

from src.config import Settings, load_settings
from src.service.build import Components, build_components, start_logging
from src.ui.case_detail import show_case_detail
from src.ui.new_case import show_new_case
from src.ui.runs_costs import show_runs_costs


def main(settings: Settings) -> None:
    """Show the app: New Case, Case Detail and Runs & Costs.

    Settings are passed in, so tests can run the app with their own.
    """
    # No page_title here: each page's own title names the browser tab.
    st.set_page_config(layout="wide")
    components = session_components(settings)
    # st.Page takes a function with no arguments; functools.partial makes one
    # that calls the page function with the settings and components.
    case_detail = st.Page(
        functools.partial(show_case_detail, settings, components),
        title="Case Detail",
        icon=":material/description:",
        url_path="case-detail",
    )
    new_case = st.Page(
        functools.partial(show_new_case, settings, components, case_detail),
        title="New Case",
        icon=":material/add_circle:",
        url_path="new-case",
        default=True,
    )
    runs_costs = st.Page(
        functools.partial(show_runs_costs, settings, components),
        title="Runs & Costs",
        icon=":material/monitoring:",
        url_path="runs-and-costs",
    )
    st.navigation([new_case, case_detail, runs_costs]).run()


def session_components(settings: Settings) -> Components:
    """Return the case store, records, policy and LangSmith client for this session.

    They are built on the session's first run and kept in st.session_state,
    Streamlit's store for one browser session, so the policy and records load
    once rather than on every click.
    """
    if "components" not in st.session_state:
        st.session_state["components"] = build_components(settings)
    components: Components = st.session_state["components"]
    return components


# Streamlit runs this file as the main script.
if __name__ == "__main__":
    app_settings = load_settings()
    start_logging(app_settings)
    main(app_settings)
