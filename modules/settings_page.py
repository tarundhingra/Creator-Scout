"""Settings & Live API Configuration Diagnostics."""

import streamlit as st

from config.settings import (
    DEFAULT_GENRES,
    DEFAULT_MARKETS,
    GEMINI_MODEL,
    get_api_key_and_source,
)
from database.db import get_all_authors
from services.gemini_service import test_gemini_connection
from services.search_service import test_tavily_connection


def render_settings() -> None:
    st.title("Settings / API Configuration")
    st.caption("Configure your live API keys via `.env`, Streamlit Secrets, or session-only overrides (never persisted to disk or DB).")

    gem_key, gem_src = get_api_key_and_source("GEMINI_API_KEY", "gemini_api_key_override")
    tav_key, tav_src = get_api_key_and_source("TAVILY_API_KEY", "tavily_api_key_override")

    c1, c2, c3 = st.columns(3)
    c1.metric("Locked LLM Model", GEMINI_MODEL)
    c2.metric("Gemini API Key", "Configured" if gem_key else "Missing", delta=gem_src)
    c3.metric("Tavily API Key", "Configured" if tav_key else "Missing", delta=tav_src)

    st.info(
        f"**Exclusive LLM Policy:** Every AI feature in CreatorScout calls `{GEMINI_MODEL}`. "
        "No fallback models, alternative LLM providers, or mock responses are enabled."
    )

    with st.form("api_keys_form"):
        new_gem = st.text_input("Session GEMINI_API_KEY (memory only)", type="password")
        new_tav = st.text_input("Session TAVILY_API_KEY (memory only)", type="password")
        if st.form_submit_button("Apply Session Keys"):
            if new_gem.strip():
                st.session_state["gemini_api_key_override"] = new_gem.strip()
            if new_tav.strip():
                st.session_state["tavily_api_key_override"] = new_tav.strip()
            st.success("Session keys applied in memory (not written to disk).")
            st.rerun()

    t1, t2 = st.columns(2)
    with t1:
        if st.button(f"Test Gemini (`{GEMINI_MODEL}`)", type="primary"):
            res = test_gemini_connection()
            if res["ok"] == "true":
                st.success(res["message"])
            else:
                st.error(res["message"])
    with t2:
        if st.button("Test Tavily Search API"):
            res = test_tavily_connection()
            if res["ok"] == "true":
                st.success(res["message"])
            else:
                st.error(res["message"])

    st.divider()
    st.subheader("Database Status")
    authors = get_all_authors()
    st.write(f"Current CRM records: **{len(authors)}** genuine author record(s).")

    st.subheader("Target Markets & Genres")
    st.write("**Markets:** " + ", ".join(f"{k} ({v})" for k, v in DEFAULT_MARKETS.items()))
    st.write("**Genres:** " + ", ".join(DEFAULT_GENRES))
