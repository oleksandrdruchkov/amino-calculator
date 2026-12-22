"""Profile inputs and language shared by the calculator and the article page."""

import streamlit as st

PROFILE_DEFAULTS = {"body_weight": 75.0, "protein_target_per_kg": 1.2}


def browser_language():
    """Ukrainian for a Ukrainian browser, English for everyone else."""
    return "uk" if (st.context.locale or "").lower().startswith("uk") else "en"


def keep_calculator_state():
    """Call on every page, before the widgets.

    Streamlit drops a widget's value once its page is left. Re-assigning it on
    each run keeps it, so the profile is unchanged after reading the article.
    """
    for key, default in PROFILE_DEFAULTS.items():
        st.session_state[key] = st.session_state.get(key, default)
