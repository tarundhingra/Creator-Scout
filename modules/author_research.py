"""Module: Live Author Research & Enrichment (Gemini 3.5 Flash Lite ONLY)."""

from datetime import datetime, timezone

import streamlit as st

from config.settings import GEMINI_MODEL, get_gemini_api_key
from database.db import (
    add_author_source,
    get_all_authors,
    get_author_by_id,
    get_author_evidence,
    get_author_sources,
    replace_author_evidence,
    update_author_fields,
    update_author_stage,
)
from prompts.ai_prompts import build_research_prompt
from services.gemini_service import AuthorResearchOutput, GeminiServiceError, generate_structured_json
from services.website_service import fetch_public_page
from utils.helpers import format_author_label


def render_author_research() -> None:
    st.title("Author Research")
    st.caption(
        f"Live public source extraction + `{GEMINI_MODEL}` structured analysis. "
        "Separates Verified Facts, AI Hypotheses, and Unknowns."
    )

    gem_ready = bool(get_gemini_api_key())
    if not gem_ready:
        st.error(
            f"**GEMINI_API_KEY is required** for live author research with `{GEMINI_MODEL}`. "
            "Configure it in `.env`, Streamlit Secrets, or **Settings / API Config**."
        )

    authors = get_all_authors()
    if not authors:
        st.info("No authors in CRM yet. Add or discover real authors in **Author Discovery**.")
        return

    labels = {format_author_label(a): a["id"] for a in authors}
    author_id = labels[st.selectbox("Select Author Profile", list(labels.keys()))]
    author = get_author_by_id(author_id)
    if not author:
        return

    with st.container(border=True):
        c1, c2, c3, c4 = st.columns([2, 1, 1, 1])
        c1.markdown(f"### {author['author_name']}")
        c2.metric("Country", author.get("country") or "Unknown")
        c3.metric("Language", author.get("language") or "Unknown")
        c4.metric("Genre", author.get("genre") or "Unknown")

    target_url = author.get("portfolio_url") or author.get("website_url") or ""
    st.caption(f"Primary public URL: `{target_url or 'None provided'}` · Model: `{GEMINI_MODEL}`")

    if st.button("Run / Refresh Live Research", type="primary", disabled=not gem_ready):
        with st.spinner(f"Fetching public source & analyzing with `{GEMINI_MODEL}`..."):
            web_res = fetch_public_page(target_url, check_robots=True) if target_url else {
                "status": "not_provided", "source_url": "", "title": "", "meta_description": "", "text_excerpt": "", "error": "No URL provided."
            }
            if target_url:
                add_author_source(
                    author_id,
                    web_res.get("source_url") or target_url,
                    source_type="portfolio",
                    title=web_res.get("title", ""),
                    fetch_status=web_res.get("status", "unavailable"),
                    extracted_excerpt=web_res.get("text_excerpt", "")[:2000],
                )

            try:
                parsed = generate_structured_json(build_research_prompt(author, web_res), AuthorResearchOutput)
                update_author_fields(author_id, {
                    "bio": parsed.get("bio") or author.get("bio", ""),
                    "country": parsed.get("country") if parsed.get("country") != "Unknown" else author.get("country", "Unknown"),
                    "language": parsed.get("language") if parsed.get("language") != "Unknown" else author.get("language", "Unknown"),
                    "genre": parsed.get("primary_genre") if parsed.get("primary_genre") != "Unknown" else author.get("genre", "Unknown"),
                    "published_works": parsed.get("published_works") or author.get("published_works", []),
                    "serial_works_count": parsed.get("serial_works_count") if parsed.get("serial_works_count") is not None else author.get("serial_works_count"),
                    "publishing_activity": parsed.get("publishing_activity") or author.get("publishing_activity", "Unknown"),
                    "reader_engagement_signals": parsed.get("reader_engagement_signals") or author.get("reader_engagement_signals", ""),
                    "community_presence": parsed.get("community_presence") or author.get("community_presence", ""),
                    "public_contact_route": parsed.get("public_contact_route") or author.get("public_contact_route", ""),
                })
                src = web_res.get("source_url") or target_url
                ev_items = []
                for f in parsed.get("verified_facts", []):
                    ev_items.append({"evidence_type": "verified_fact", "claim_text": f, "source_url": src, "confidence": parsed.get("research_confidence", "medium")})
                for h in parsed.get("ai_hypotheses", []):
                    ev_items.append({"evidence_type": "ai_hypothesis", "claim_text": h, "source_url": "", "confidence": "low"})
                if parsed.get("pocket_fm_ugc_fit"):
                    ev_items.append({"evidence_type": "ai_hypothesis", "claim_text": f"Pocket FM UGC fit: {parsed['pocket_fm_ugc_fit']}", "source_url": "", "confidence": "low"})
                for mi in parsed.get("missing_information", []):
                    ev_items.append({"evidence_type": "missing_info", "claim_text": mi, "source_url": "", "confidence": "unknown"})
                replace_author_evidence(author_id, ev_items)

                ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
                st.session_state["last_research_at"] = ts
                if author["stage"] == "Discovered":
                    update_author_stage(author_id, "Researched", reason=f"Live research via {GEMINI_MODEL} ({ts}).")
                st.success(f"Research completed via `{parsed.get('_model_used')}` at {ts}.")
                st.rerun()
            except GeminiServiceError as exc:
                st.error(str(exc))

    st.divider()
    p_left, p_right = st.columns([1.2, 1])
    with p_left:
        st.subheader("Author Profile")
        st.write(f"**Bio:** {author.get('bio') or 'Unknown'}")
        works = author.get("published_works") or []
        st.write("**Published Works:** " + (", ".join(works) if works else "Unknown"))
        st.write(f"**Serial Works Count:** {author['serial_works_count'] if author.get('serial_works_count') is not None else 'Unknown'}")
        st.write(f"**Publishing Activity:** {author.get('publishing_activity') or 'Unknown'}")
        st.write(f"**Engagement Signals:** {author.get('reader_engagement_signals') or 'Unknown'}")
        st.write(f"**Community Presence:** {author.get('community_presence') or 'Unknown'}")
        st.write(f"**Public Contact Route:** {author.get('public_contact_route') or 'Unknown'}")

    with p_right:
        st.subheader("Sources & Timestamps")
        sources = get_author_sources(author_id)
        if sources:
            for s in sources[:8]:
                st.markdown(f"- `{s['fetch_status']}` · [{s['source_url']}]({s['source_url']}) *(fetched {s['fetched_at']})*")
        else:
            st.caption("No fetched sources recorded yet.")

    st.divider()
    st.subheader("Verified Facts vs AI Hypotheses vs Unknown Information")
    evidence = get_author_evidence(author_id)
    e1, e2, e3 = st.columns(3)
    with e1:
        st.markdown("#### Verified Facts")
        facts = [e for e in evidence if e["evidence_type"] == "verified_fact"]
        for item in facts:
            src = f" ([source]({item['source_url']}))" if item.get("source_url") else ""
            st.success(f"{item['claim_text']}{src}")
        if not facts:
            st.caption("None recorded yet.")
    with e2:
        st.markdown("#### AI Hypotheses")
        hyps = [e for e in evidence if e["evidence_type"] == "ai_hypothesis"]
        for item in hyps:
            st.info(item["claim_text"])
        if not hyps:
            st.caption("None recorded yet.")
    with e3:
        st.markdown("#### Unknown / Missing")
        miss = [e for e in evidence if e["evidence_type"] == "missing_info"]
        for item in miss:
            st.warning(item["claim_text"])
        if not miss:
            st.caption("None flagged.")
