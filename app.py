"""CreatorScout — Live Author Acquisition & Activation OS (Gemini 3.5 Flash Lite)."""

import streamlit as st

from config.settings import (
    APP_NAME,
    APP_SUBTITLE,
    GEMINI_MODEL,
    get_gemini_api_key,
    get_tavily_api_key,
)
from database.db import init_db
from modules.author_research import render_author_research
from modules.community_copilot import render_community_copilot
from modules.crm_pipeline import render_crm_pipeline
from modules.discover_authors import render_discover_authors
from modules.growth_analytics import render_growth_analytics
from modules.onboarding_automations import render_onboarding_automations
from modules.outreach_studio import render_outreach_studio
from modules.overview import render_overview
from modules.scoring_page import render_scoring_page
from modules.settings_page import render_settings

st.set_page_config(
    page_title=f"{APP_NAME} · {APP_SUBTITLE}",
    page_icon="🧭",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    .block-container {
        padding-top: 1.4rem;
        padding-bottom: 2.2rem;
    }
    div[data-testid="stMetric"] {
        background-color: rgba(148, 163, 184, 0.08);
        border: 1px solid rgba(148, 163, 184, 0.22);
        border-radius: 10px;
        padding: 12px 14px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# Initialize database cleanly (never auto-seeds synthetic or demo data)
init_db()

PAGES = {
    "Dashboard": render_overview,
    "Author Discovery": render_discover_authors,
    "Author Research": render_author_research,
    "Author Scoring": render_scoring_page,
    "Outreach Studio": render_outreach_studio,
    "CRM": render_crm_pipeline,
    "Onboarding": render_onboarding_automations,
    "Community Copilot": render_community_copilot,
    "Growth Analytics": render_growth_analytics,
    "Settings / API Config": render_settings,
}

with st.sidebar:
    st.markdown(f"## {APP_NAME}")
    st.caption(APP_SUBTITLE)
    st.divider()
    selected_page = st.radio(
        "Navigation",
        list(PAGES.keys()),
        label_visibility="collapsed",
    )
    st.divider()
    gem_ok = bool(get_gemini_api_key())
    tav_ok = bool(get_tavily_api_key())
    st.caption(f"**Model:** `{GEMINI_MODEL}`")
    st.caption(("🟢 Gemini API Key Set" if gem_ok else "🔴 Gemini API Key Missing"))
    st.caption(("🟢 Tavily API Key Set" if tav_ok else "🟡 Tavily API Key Missing"))
    if st.session_state.get("last_research_at"):
        st.caption(f"**Last Research:** {st.session_state['last_research_at']}")

PAGES[selected_page]()
