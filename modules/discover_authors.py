"""Module B: Live Author Discovery via Tavily Search + Gemini 3.5 Flash Lite."""

import pandas as pd
import streamlit as st

from config.settings import (
    AUTHOR_TYPES,
    DEFAULT_GENRES,
    DEFAULT_LANGUAGES,
    DEFAULT_MARKETS,
    DISCOVERY_CHANNELS,
    GEMINI_MODEL,
    get_gemini_api_key,
    get_tavily_api_key,
)
from database.db import add_author_source, extract_platform_name, find_duplicate_author, upsert_or_attach_author
from prompts.ai_prompts import build_discovery_extraction_prompt
from services.gemini_service import (
    AuthorDiscoveryExtractionOutput,
    GeminiServiceError,
    generate_structured_json,
)
from services.search_service import search_public_authors
from services.website_service import fetch_public_page
from utils.helpers import standardize_authors_dataframe


def render_discover_authors() -> None:
    st.title("Author Discovery")
    st.caption(
        f"Discover real fiction authors via live Tavily Search + `{GEMINI_MODEL}` extraction, validated CSV import, or manual entry."
    )

    with st.expander("Search & Campaign Targeting", expanded=True):
        c1, c2, c3, c4 = st.columns(4)
        markets = list(DEFAULT_MARKETS.keys()) + ["Other"]
        target_country = c1.selectbox("Target Country", markets, index=0)
        default_lang = DEFAULT_MARKETS.get(target_country, "English")
        target_language = c2.selectbox(
            "Target Language",
            DEFAULT_LANGUAGES,
            index=DEFAULT_LANGUAGES.index(default_lang) if default_lang in DEFAULT_LANGUAGES else 0,
        )
        target_genre = c3.selectbox("Fiction Genre", DEFAULT_GENRES, index=2)
        target_type = c4.selectbox("Author Type", AUTHOR_TYPES, index=0)

        c5, c6, c7 = st.columns([1.2, 1.8, 1])
        platform_hint = c5.text_input("Publishing Platform (optional)", placeholder="e.g., Wattpad, Substack, personal site")
        keywords = c6.text_input(
            "Search Keywords",
            value=f"{target_country} {target_language} {target_genre} fiction author serialized stories",
        )
        max_results = c7.number_input("Max Results", min_value=3, max_value=15, value=8)

        st.session_state["campaign_target"] = {
            "country": target_country if target_country != "Other" else "",
            "language": target_language,
            "genre": target_genre,
        }

    tab_search, tab_manual, tab_csv, tab_url = st.tabs([
        "1. Live Web Search (Tavily + Gemini)",
        "2. Manual Author Entry",
        "3. CSV Import",
        "4. Inspect Public URL",
    ])

    with tab_search:
        tav_ready = bool(get_tavily_api_key())
        gem_ready = bool(get_gemini_api_key())

        if not tav_ready:
            st.error(
                "**TAVILY_API_KEY is not configured.** Automated web discovery requires a Tavily Search API key. "
                "Add it in `.env`, Streamlit Secrets, or **Settings / API Config**, or use Manual Entry / CSV Import."
            )
        if not gem_ready:
            st.warning(
                "**GEMINI_API_KEY is not configured.** Structured author extraction with "
                f"`{GEMINI_MODEL}` requires a Gemini API key."
            )

        query = f"{keywords} {platform_hint}".strip()
        if st.button("Run Live Tavily Search", type="primary", disabled=not tav_ready):
            with st.spinner("Querying Tavily Search API for live public results..."):
                res = search_public_authors(query, max_results=int(max_results))
            if not res["ok"]:
                st.error(res["message"])
            else:
                st.session_state["live_tavily_results"] = res["results"]
                st.session_state["live_tavily_retrieved_at"] = res["retrieved_at"]
                st.session_state.pop("live_extracted_candidates", None)
                st.success(f"{res['message']} (retrieved at {res['retrieved_at']})")

        results = st.session_state.get("live_tavily_results") or []
        if results:
            st.caption(f"Live search results retrieved at `{st.session_state.get('live_tavily_retrieved_at')}`")
            if st.button(f"Extract Structured Candidates with `{GEMINI_MODEL}`", disabled=not gem_ready):
                with st.spinner(f"Analyzing search results with `{GEMINI_MODEL}`..."):
                    try:
                        prompt = build_discovery_extraction_prompt(
                            results, target_country, target_language, target_genre
                        )
                        parsed = generate_structured_json(prompt, AuthorDiscoveryExtractionOutput)
                        st.session_state["live_extracted_candidates"] = parsed
                    except GeminiServiceError as exc:
                        st.error(str(exc))

            extracted = st.session_state.get("live_extracted_candidates")
            if extracted:
                st.success(f"Extracted {len(extracted.get('candidates', []))} candidate(s) using `{extracted.get('_model_used')}`.")
                if extracted.get("notes"):
                    st.caption(extracted["notes"])
                for idx, cand in enumerate(extracted.get("candidates", [])):
                    with st.container(border=True):
                        st.markdown(f"**{cand['author_name']}** · {cand.get('country', 'Unknown')} · {cand.get('language', 'Unknown')} · {cand.get('genre', 'Unknown')}")
                        if cand.get("source_url"):
                            st.markdown(f"Source: [{cand['source_url']}]({cand['source_url']})")
                        st.write(cand.get("evidence_summary", ""))
                        if st.button("Save to CRM as Discovered", key=f"save_cand_{idx}"):
                            cand_url = cand.get("source_url", "")
                            cand_platform = extract_platform_name(
                                cand_url,
                                cand["publishing_platforms"][0] if cand.get("publishing_platforms") else "",
                            )
                            aid, was_created = upsert_or_attach_author(
                                {
                                    "author_name": cand["author_name"],
                                    "country": cand.get("country") or "Unknown",
                                    "language": cand.get("language") or "Unknown",
                                    "genre": cand.get("genre") or "Unknown",
                                    "author_type": cand.get("author_type") or target_type,
                                    "portfolio_url": cand_url,
                                    "platform_name": cand_platform,
                                    "discovery_channel": "Tavily Web Search",
                                    "notes": cand.get("evidence_summary", ""),
                                },
                                source_url=cand_url,
                                source_type="tavily_search",
                                source_title=cand["author_name"],
                                source_fetch_status="search_snippet",
                                source_excerpt=cand.get("evidence_summary", ""),
                            )
                            if was_created:
                                st.success(f"Saved **{cand['author_name']}** to CRM (ID {aid}).")
                            else:
                                st.info(f"Updated existing author (ID {aid}) and attached source URL.")
            else:
                for idx, item in enumerate(results):
                    with st.container(border=True):
                        st.markdown(f"**{item['title']}**  \n[{item['url']}]({item['url']})")
                        st.caption(item["snippet"][:300])
                        if st.button("Quick Add URL", key=f"raw_add_{idx}"):
                            aid, was_created = upsert_or_attach_author(
                                {
                                    "author_name": item["title"][:80] or "Unnamed Author",
                                    "portfolio_url": item["url"],
                                    "platform_name": extract_platform_name(item["url"]),
                                    "discovery_channel": "Tavily Web Search",
                                    "notes": item["snippet"][:400],
                                },
                                source_url=item["url"],
                                source_type="tavily_search",
                                source_title=item["title"],
                                source_fetch_status="search_snippet",
                                source_excerpt=item["snippet"],
                            )
                            if was_created:
                                st.success(f"Saved to CRM (ID {aid}).")
                            else:
                                st.info(f"Attached new source to existing author (ID {aid}).")

    with tab_manual:
        with st.form("manual_author_form", clear_on_submit=True):
            col1, col2 = st.columns(2)
            a_name = col1.text_input("Author Name *")
            a_country = col2.text_input("Country (or Unknown)", value="Unknown")
            a_lang = col1.text_input("Writing Language (or Unknown)", value="Unknown")
            a_genre = col2.text_input("Primary Genre (or Unknown)", value="Unknown")
            a_portfolio = col1.text_input("Portfolio URL")
            a_website = col2.text_input("Website URL")
            a_contact_url = col1.text_input("Public Professional Contact URL")
            a_comm_url = col2.text_input("Community Profile URL")
            a_works = col1.text_input("Published Works (semicolon-separated)")
            a_serial_count = col2.text_input("Identifiable Serial Works Count")
            a_notes = st.text_area("Notes / Verified Context")

            if st.form_submit_button("Add Author", type="primary"):
                if not a_name.strip():
                    st.error("Author Name is required.")
                else:
                    aid, was_created = upsert_or_attach_author(
                        {
                            "author_name": a_name,
                            "country": a_country or "Unknown",
                            "language": a_lang or "Unknown",
                            "genre": a_genre or "Unknown",
                            "portfolio_url": a_portfolio,
                            "website_url": a_website,
                            "contact_url": a_contact_url,
                            "community_profile_url": a_comm_url,
                            "platform_name": extract_platform_name(a_portfolio or a_website),
                            "author_type": target_type,
                            "discovery_channel": "Manual Entry",
                            "published_works": a_works,
                            "serial_works_count": a_serial_count if a_serial_count.strip().isdigit() else None,
                            "notes": a_notes,
                        },
                        source_url=a_portfolio or a_website,
                        source_type="manual",
                        source_title=a_name,
                        source_fetch_status="manual_entry",
                    )
                    if was_created:
                        st.success(f"Added **{a_name}** (ID {aid}).")
                    else:
                        st.info(f"Matched existing author identity (ID {aid}); updated missing fields & attached source.")

    with tab_csv:
        st.markdown("Required columns: `Author Name`, `Country`, `Language`, `Genre`.")
        uploaded = st.file_uploader("Upload Authors CSV", type=["csv"])
        if uploaded is not None:
            try:
                cleaned_df, errors = standardize_authors_dataframe(pd.read_csv(uploaded))
                if errors:
                    for err in errors:
                        st.error(err)
                else:
                    st.success(f"Validated {len(cleaned_df)} row(s).")
                    st.dataframe(cleaned_df.head(20), use_container_width=True)
                    if st.button("Import Validated Authors", type="primary"):
                        added = updated = 0
                        for _, row in cleaned_df.iterrows():
                            src_url = row["Portfolio URL"] or row["Website URL"]
                            _, was_created = upsert_or_attach_author(
                                {
                                    "author_name": row["Author Name"],
                                    "country": row["Country"] or "Unknown",
                                    "language": row["Language"] or "Unknown",
                                    "genre": row["Genre"] or "Unknown",
                                    "portfolio_url": row["Portfolio URL"],
                                    "website_url": row["Website URL"],
                                    "contact_url": row["Public Professional Contact URL"],
                                    "community_profile_url": row["Community Profile URL"],
                                    "platform_name": extract_platform_name(src_url),
                                    "author_type": row["Author Type"] or "Unknown",
                                    "serial_works_count": row["Serial Works Count"],
                                    "publishing_activity": row["Publishing Activity"] or "Unknown",
                                    "published_works": row["Published Works"],
                                    "reader_engagement_signals": row["Reader Engagement Signals"],
                                    "community_presence": row["Community Presence"],
                                    "public_contact_route": row["Public Contact Route"],
                                    "discovery_channel": "CSV Import",
                                    "notes": row["Notes"],
                                },
                                source_url=src_url,
                                source_type="csv_import",
                                source_title=row["Author Name"],
                                source_fetch_status="csv_import",
                            )
                            if was_created:
                                added += 1
                            else:
                                updated += 1
                        st.success(f"Imported **{added}** new author(s). Updated/attached sources for **{updated}** existing author(s).")
            except Exception as exc:
                st.error(f"Failed to parse CSV: {exc}")

    with tab_url:
        test_url = st.text_input("Public Author URL", placeholder="https://example-author.com/serials")
        check_robots = st.checkbox("Respect robots.txt", value=True)
        if st.button("Fetch Public Page"):
            if not test_url.strip():
                st.warning("Enter a public URL.")
            else:
                res = fetch_public_page(test_url, check_robots=check_robots)
                if res["status"] == "success":
                    st.success(f"Fetched: {res['source_url']}")
                    st.write("**Title:**", res["title"] or "N/A")
                    st.text_area("Extracted Text", value=res["text_excerpt"][:2000], height=180)
                else:
                    st.warning(f"Status: `{res['status']}` — {res['error']}")
