"""Module H: Live Growth Analytics Dashboard (Strict Real DB Records)."""

import pandas as pd
import plotly.express as px
import streamlit as st

from config.settings import GEMINI_MODEL, get_gemini_api_key
from database.db import get_all_authors, get_stage_history
from modules.overview import compute_funnel_metrics
from prompts.ai_prompts import build_growth_insights_prompt
from services.gemini_service import GeminiServiceError, GrowthInsightsOutput, generate_structured_json


def _pct(num: int, den: int) -> str:
    return f"{(num / den * 100.0):.1f}%" if den > 0 else "N/A"


def render_growth_analytics() -> None:
    st.title("Growth Analytics")
    st.caption("Calculated strictly from real database records and events. Zero fabricated metrics.")

    authors = get_all_authors()
    if not authors:
        st.info(
            "**No analytics data yet.** Add real authors via **Author Discovery** or CSV import "
            "and progress them through the CRM to populate live conversion analytics."
        )
        return

    m = compute_funnel_metrics(authors)
    df = pd.DataFrame(authors)

    r1, r2, r3, r4, r5 = st.columns(5)
    r1.metric("Qualification Rate", _pct(m["qualified"], m["discovered"]))
    r2.metric("Outreach → Interested", _pct(m["interested"], m["outreach_sent"]))
    r3.metric("Interested → Registered", _pct(m["registered"], m["interested"]))
    r4.metric("Reg → First Publication", _pct(m["first_pub"], m["registered"]))
    r5.metric("First Pub → Activated", _pct(m["activated"], m["first_pub"]))

    cost_df = df.dropna(subset=["acquisition_cost"]) if "acquisition_cost" in df.columns else pd.DataFrame()
    total_cost = float(cost_df["acquisition_cost"].sum()) if not cost_df.empty else None
    cpa = (total_cost / m["activated"]) if (total_cost is not None and m["activated"] > 0) else None

    history = get_stage_history()
    ttfp_days = None
    if history:
        hdf = pd.DataFrame(history)
        hdf["changed_at"] = pd.to_datetime(hdf["changed_at"], errors="coerce")
        reg_t = hdf[hdf["to_stage"] == "Registered"].groupby("author_id")["changed_at"].min()
        pub_t = hdf[hdf["to_stage"] == "First Publication"].groupby("author_id")["changed_at"].min()
        joined = pd.concat([reg_t.rename("reg"), pub_t.rename("pub")], axis=1).dropna()
        if not joined.empty:
            diffs = (joined["pub"] - joined["reg"]).dt.total_seconds() / 86400.0
            diffs = diffs[diffs >= 0]
            if not diffs.empty:
                ttfp_days = round(float(diffs.mean()), 1)

    m1, m2, m3 = st.columns(3)
    m1.metric("Avg Time to First Publication", f"{ttfp_days} days" if ttfp_days is not None else "Insufficient events")
    m2.metric("Recorded Acquisition Spend", f"${total_cost:,.2f}" if total_cost is not None else "No cost data")
    m3.metric("Cost per Activated Author", f"${cpa:,.2f}" if cpa is not None else "N/A")

    st.divider()
    c1, c2 = st.columns(2)
    with c1:
        st.subheader("Authors by Country")
        by_c = df.groupby("country", as_index=False).agg(Total=("id", "count"), Activated=("stage", lambda s: (s == "Activated").sum()))
        st.plotly_chart(px.bar(by_c, x="country", y=["Total", "Activated"], barmode="group"), use_container_width=True)
    with c2:
        st.subheader("Authors by Genre")
        by_g = df.groupby("genre", as_index=False).agg(Total=("id", "count"), Activated=("stage", lambda s: (s == "Activated").sum()))
        st.plotly_chart(px.bar(by_g, x="genre", y=["Total", "Activated"], barmode="group"), use_container_width=True)

    st.divider()
    if st.button(f"Generate AI Analytics Summary (`{GEMINI_MODEL}`)", disabled=not bool(get_gemini_api_key())):
        with st.spinner(f"Calling `{GEMINI_MODEL}`..."):
            try:
                res = generate_structured_json(build_growth_insights_prompt(m), GrowthInsightsOutput)
                st.write(res.get("executive_summary", ""))
                for a in res.get("recommended_actions", []):
                    st.markdown(f"- {a}")
            except GeminiServiceError as exc:
                st.error(str(exc))

    st.download_button(
        "Download Pipeline CSV",
        data=df.to_csv(index=False).encode("utf-8"),
        file_name="creatorscout_authors_pipeline.csv",
        mime="text/csv",
    )
