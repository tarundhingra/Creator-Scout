"""Module G: Live Community Engagement Copilot (Gemini 3.5 Flash Lite ONLY)."""

import pandas as pd
import streamlit as st

from config.settings import COMMUNITY_CATEGORIES, GEMINI_MODEL, get_gemini_api_key
from database.db import add_community_message, get_community_messages, update_community_message
from prompts.ai_prompts import build_community_prompt
from services.gemini_service import (
    CommunityClassificationOutput,
    GeminiServiceError,
    generate_structured_json,
)


def render_community_copilot() -> None:
    st.title("Community Copilot")
    st.caption(
        f"Classify user-imported Discord/Reddit/Facebook messages using `{GEMINI_MODEL}`. "
        "No live platform scraping or automated posting — all replies require human review."
    )

    gem_ready = bool(get_gemini_api_key())
    if not gem_ready:
        st.error(
            f"**GEMINI_API_KEY is required** to classify messages and draft responses with `{GEMINI_MODEL}`."
        )

    # User-provided knowledge base (no fake/sample policy documents)
    if "user_kb_docs" not in st.session_state:
        st.session_state["user_kb_docs"] = []
    kb_docs = st.session_state["user_kb_docs"]

    tab_inbox, tab_import, tab_kb = st.tabs([
        "Message Queue",
        "Import Messages (Manual / CSV)",
        "Knowledge Base Docs",
    ])

    with tab_inbox:
        msgs = get_community_messages()
        if not msgs:
            st.info("No community messages imported yet. Import genuine messages in the **Import Messages** tab.")
        else:
            for m in msgs:
                with st.container(border=True):
                    h1, h2, h3 = st.columns([2, 1.2, 1])
                    h1.markdown(f"**{m['sender_handle']}** in `{m['channel_name']}` · *{m['source_platform']}*")
                    h2.write(f"Category: `{m['category']}`")
                    h3.write(f"Status: `{m['status']}`")
                    st.write(m["message_text"])

                    edited_resp = st.text_area(
                        "Suggested Response (Review Before Sending)",
                        value=m.get("approved_response") or m.get("suggested_response") or "",
                        height=100,
                        key=f"cm_resp_{m['id']}",
                    )
                    b1, b2, b3, b4 = st.columns(4)
                    if b1.button(f"Analyze ({GEMINI_MODEL})", key=f"cm_cls_{m['id']}", disabled=not gem_ready):
                        with st.spinner(f"Classifying with `{GEMINI_MODEL}`..."):
                            try:
                                res = generate_structured_json(
                                    build_community_prompt(m["message_text"], kb_docs, COMMUNITY_CATEGORIES),
                                    CommunityClassificationOutput,
                                )
                                update_community_message(m["id"], {
                                    "category": res["category"],
                                    "suggested_response": res["suggested_response"],
                                    "source_docs": res["source_doc_ids"],
                                    "confidence": res["confidence"],
                                    "needs_escalation": 1 if res["needs_escalation"] else 0,
                                    "status": "Escalated" if res["needs_escalation"] else "Drafted",
                                })
                                st.rerun()
                            except GeminiServiceError as exc:
                                st.error(str(exc))
                    if b2.button("Approve", key=f"cm_app_{m['id']}", type="primary"):
                        update_community_message(m["id"], {"approved_response": edited_resp, "status": "Approved"})
                        st.rerun()
                    if b3.button("Resolve", key=f"cm_res_{m['id']}"):
                        update_community_message(m["id"], {"approved_response": edited_resp, "status": "Resolved"})
                        st.rerun()
                    if b4.button("Escalate", key=f"cm_esc_{m['id']}"):
                        update_community_message(m["id"], {"needs_escalation": 1, "status": "Escalated"})
                        st.rerun()

    with tab_import:
        with st.form("import_comm_msg", clear_on_submit=True):
            c1, c2 = st.columns(2)
            platform = c1.selectbox("Source Platform", ["Discord (Manual Import)", "Reddit (Manual Import)", "Facebook Group (Manual Import)"])
            handle = c2.text_input("Sender Handle")
            ch = st.text_input("Channel / Group Name")
            text = st.text_area("Message Text")
            if st.form_submit_button("Import Message", type="primary") and text.strip():
                add_community_message({
                    "source_platform": platform,
                    "sender_handle": handle or "Unknown",
                    "channel_name": ch or "Unknown",
                    "message_text": text,
                    "category": "Unclassified",
                    "status": "New",
                })
                st.success("Message imported. Run live classification from the Message Queue tab.")
                st.rerun()

        csv_up = st.file_uploader("Or upload CSV (`sender_handle`, `channel_name`, `message_text`)", type=["csv"])
        if csv_up is not None:
            cdf = pd.read_csv(csv_up)
            if "message_text" not in cdf.columns:
                st.error("CSV must contain a `message_text` column.")
            elif st.button("Import CSV Messages"):
                cnt = 0
                for _, row in cdf.iterrows():
                    txt = str(row.get("message_text", "")).strip()
                    if txt:
                        add_community_message({
                            "source_platform": "CSV Import",
                            "sender_handle": str(row.get("sender_handle", "Unknown")),
                            "channel_name": str(row.get("channel_name", "Unknown")),
                            "message_text": txt,
                            "category": "Unclassified",
                            "status": "New",
                        })
                        cnt += 1
                st.success(f"Imported {cnt} message(s).")
                st.rerun()

    with tab_kb:
        st.caption("Add official creator documentation or FAQs here to ground Gemini 3.5 Flash Lite responses.")
        with st.form("add_kb_doc", clear_on_submit=True):
            title = st.text_input("Document Title")
            content = st.text_area("Official Policy / FAQ Text")
            if st.form_submit_button("Add Document") and title.strip() and content.strip():
                kb_docs.append({"id": f"doc-{len(kb_docs)+1}", "title": title.strip(), "content": content.strip()})
                st.success("Added document to session knowledge base.")
        for doc in kb_docs:
            with st.container(border=True):
                st.markdown(f"**{doc['title']}** (`{doc['id']}`)")
                st.write(doc["content"])
