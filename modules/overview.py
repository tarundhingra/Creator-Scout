"""Module A: Live Growth Overview Dashboard (Zero Mock Data)."""

from typing import Any, Dict, List

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from config.settings import GEMINI_MODEL, get_gemini_api_key
from database.db import get_all_authors, get_stage_history
from prompts.ai_prompts import build_growth_insights_prompt
from services.gemini_service import GeminiServiceError, GrowthInsightsOutput, generate_structured_json


def compute_funnel_metrics(authors: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Compute strict, event-faithful funnel counts from real database records."""
    discovered = len(authors)
    researched = sum(1 for a in authors if a.get("fact_count", 0) > 0 or a.get("stage") != "Discovered")
    qualified = sum(
        1 for a in authors
        if a.get("priority_category") in ("High Priority", "Medium Priority")
        or a.get("stage") in ("Qualified", "Outreach Drafted", "Outreach Sent", "Interested", "Registered", "First Publication", "Activated")
    )
    outreach_drafts = sum(int(a.get("outreach_draft_count") or 0) for a in authors)
    outreach_sent = sum(1 for a in authors if int(a.get("outreach_sent_count") or 0) > 0)
    interested = sum(1 for a in authors if a.get("stage") in ("Interested", "Registered", "First Publication", "Activated"))
    registered = sum(1 for a in authors if a.get("stage") in ("Registered", "First Publication", "Activated"))
    first_pub = sum(1 for a in authors if a.get("stage") in ("First Publication", "Activated"))
    activated = sum(1 for a in authors if a.get("stage") == "Activated")

    scores = [
        (a["override_score"] if a.get("override_score") is not None else a.get("final_score"))
        for a in authors
        if (a.get("override_score") is not None or a.get("final_score") is not None)
    ]
    avg_score = round(sum(scores) / len(scores), 1) if scores else None

    return {
        "discovered": discovered,
        "researched": researched,
        "qualified": qualified,
        "outreach_drafts": outreach_drafts,
        "outreach_sent": outreach_sent,
        "interested": interested,
        "registered": registered,
        "first_pub": first_pub,
        "activated": activated,
        "avg_score": avg_score,
    }


def compute_stage_transition_times(stage_history: List[Dict[str, Any]]) -> pd.DataFrame:
    if not stage_history:
        return pd.DataFrame()
    df = pd.DataFrame(stage_history)
    df["changed_at"] = pd.to_datetime(df["changed_at"], errors="coerce")
    df = df.dropna(subset=["changed_at"]).sort_values(["author_id", "changed_at", "id"])
    df["prev_time"] = df.groupby("author_id")["changed_at"].shift(1)
    df["prev_stage"] = df.groupby("author_id")["to_stage"].shift(1)
    df = df.dropna(subset=["prev_time"])
    df["days"] = (df["changed_at"] - df["prev_time"]).dt.total_seconds() / 86400.0
    df = df[df["days"] >= 0]
    if df.empty:
        return pd.DataFrame()
    grouped = (
        df.groupby(["prev_stage", "to_stage"], as_index=False)["days"]
        .mean()
        .rename(columns={"prev_stage": "From Stage", "to_stage": "To Stage", "days": "Avg Days"})
    )
    grouped["Avg Days"] = grouped["Avg Days"].round(1)
    grouped["Transition"] = grouped["From Stage"] + " → " + grouped["To Stage"]
    return grouped.sort_values("Avg Days", ascending=False)


def render_overview() -> None:
    st.title("Growth Overview")
    st.caption(
        f"Live Author Acquisition & Activation OS · Powered exclusively by `{GEMINI_MODEL}` · Zero synthetic data."
    )

    if not get_gemini_api_key():
        st.warning(
            "**GEMINI_API_KEY not configured.** AI-powered operations are disabled. "
            "Configure your key in `.env`, Streamlit Secrets, or **Settings / API Config**."
        )

    authors = get_all_authors()
    if not authors:
        st.info(
            "**No authors in the database yet.**\n\n"
            "Get started by:\n"
            "1. Discovering real authors via live Tavily search in **Author Discovery**.\n"
            "2. Importing a CSV of genuine authors in **Author Discovery**.\n"
            "3. Manually entering an author record in **Author Discovery**.\n\n"
            "*No fake or sample profiles are pre-loaded.*"
        )
        return

    df = pd.DataFrame(authors)
    df["created_date"] = pd.to_datetime(df["created_at"], errors="coerce").dt.date

    with st.expander("Filters (Date, Country, Language, Genre)", expanded=True):
        c1, c2, c3, c4 = st.columns(4)
        countries = sorted([c for c in df["country"].dropna().unique() if c])
        languages = sorted([l for l in df["language"].dropna().unique() if l])
        genres = sorted([g for g in df["genre"].dropna().unique() if g])
        min_date = df["created_date"].min()
        max_date = df["created_date"].max()

        sel_countries = c1.multiselect("Country", countries, default=[])
        sel_languages = c2.multiselect("Language", languages, default=[])
        sel_genres = c3.multiselect("Genre", genres, default=[])
        sel_dates = c4.date_input("Created Date Range", value=(min_date, max_date))

    fdf = df.copy()
    if sel_countries:
        fdf = fdf[fdf["country"].isin(sel_countries)]
    if sel_languages:
        fdf = fdf[fdf["language"].isin(sel_languages)]
    if sel_genres:
        fdf = fdf[fdf["genre"].isin(sel_genres)]
    if isinstance(sel_dates, (list, tuple)) and len(sel_dates) == 2:
        fdf = fdf[(fdf["created_date"] >= sel_dates[0]) & (fdf["created_date"] <= sel_dates[1])]

    m = compute_funnel_metrics(fdf.to_dict(orient="records"))

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Discovered", m["discovered"])
    k2.metric("Researched", m["researched"])
    k3.metric("Qualified", m["qualified"])
    k4.metric("Drafts Generated", m["outreach_drafts"])
    k5.metric("Confirmed Sent", m["outreach_sent"])

    k6, k7, k8, k9, k10 = st.columns(5)
    k6.metric("Interested", m["interested"])
    k7.metric("Registered", m["registered"])
    k8.metric("First Story Published", m["first_pub"])
    k9.metric("Activated Creators", m["activated"])
    k10.metric("Avg Qualification Score", f"{m['avg_score']:.1f}" if m["avg_score"] is not None else "N/A")

    st.divider()

    left, right = st.columns([1.2, 1])
    with left:
        st.subheader("Author Conversion Funnel")
        funnel_stages = [
            "Discovered", "Researched", "Qualified", "Outreach Sent",
            "Interested", "Registered", "First Publication", "Activated",
        ]
        funnel_vals = [
            m["discovered"], m["researched"], m["qualified"], m["outreach_sent"],
            m["interested"], m["registered"], m["first_pub"], m["activated"],
        ]
        fig_funnel = go.Figure(go.Funnel(
            y=funnel_stages,
            x=funnel_vals,
            textinfo="value+percent initial",
            marker={"color": ["#64748B", "#0EA5E9", "#6366F1", "#F59E0B", "#14B8A6", "#3B82F6", "#10B981", "#16A34A"]},
        ))
        fig_funnel.update_layout(height=350, margin=dict(l=10, r=10, t=20, b=10))
        st.plotly_chart(fig_funnel, use_container_width=True)

    with right:
        st.subheader("Country Distribution")
        if not fdf.empty:
            c_counts = fdf.groupby("country", as_index=False).size().rename(columns={"size": "Authors"})
            fig_c = px.bar(c_counts, x="country", y="Authors", color="country", text_auto=True)
            fig_c.update_layout(height=350, showlegend=False, margin=dict(l=10, r=10, t=20, b=10))
            st.plotly_chart(fig_c, use_container_width=True)

    st.divider()
    st.subheader("AI Growth Insights (Gemini 3.5 Flash Lite)")
    has_key = bool(get_gemini_api_key())
    if st.button("Generate Growth Recommendations", disabled=not has_key):
        with st.spinner(f"Calling `{GEMINI_MODEL}` for growth insights..."):
            try:
                res = generate_structured_json(build_growth_insights_prompt(m), GrowthInsightsOutput)
                st.session_state["overview_ai_insights"] = res
            except GeminiServiceError as exc:
                st.error(str(exc))

    insights = st.session_state.get("overview_ai_insights")
    if insights:
        st.write(insights.get("executive_summary", ""))
        c1, c2, c3 = st.columns(3)
        with c1:
            st.markdown("**Key Bottlenecks**")
            for item in insights.get("key_bottlenecks", []):
                st.markdown(f"- {item}")
        with c2:
            st.markdown("**Recommended Actions**")
            for item in insights.get("recommended_actions", []):
                st.markdown(f"- {item}")
        with c3:
            st.markdown("**Data Limitations**")
            for item in insights.get("data_limitations", []):
                st.markdown(f"- {item}")
        st.caption(f"Model used: `{insights.get('_model_used')}`")
