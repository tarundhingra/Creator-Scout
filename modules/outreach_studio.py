"""Module D: Live Multilingual Outreach Studio (Gemini 3.5 Flash Lite ONLY)."""

import streamlit as st

from config.settings import (
    DEFAULT_LANGUAGES,
    GEMINI_MODEL,
    OUTREACH_CHANNEL_LABELS,
    OUTREACH_CHANNELS,
    get_gemini_api_key,
)
from database.db import (
    approve_outreach_draft,
    get_all_authors,
    get_author_by_id,
    get_author_evidence,
    get_outreach_drafts,
    mark_outreach_draft_sent,
    save_outreach_draft,
    update_author_stage,
)
from prompts.ai_prompts import build_outreach_prompt
from services.gemini_service import (
    GeminiServiceError,
    MultilingualOutreachOutput,
    generate_structured_json,
)
from utils.helpers import format_author_label


def render_outreach_studio() -> None:
    st.title("Outreach Studio")
    st.caption(
        f"Every message is generated live using `{GEMINI_MODEL}` grounded in verified author facts. "
        "No static templates, no automatic sending."
    )

    gem_ready = bool(get_gemini_api_key())
    if not gem_ready:
        st.error(
            f"**GEMINI_API_KEY is required** to generate outreach with `{GEMINI_MODEL}`. "
            "Configure your key in `.env`, Streamlit Secrets, or **Settings / API Config**."
        )

    authors = get_all_authors()
    if not authors:
        st.info("No authors in CRM yet. Add authors in **Author Discovery**.")
        return

    labels = {format_author_label(a): a["id"] for a in authors}
    author_id = labels[st.selectbox("Select Author", list(labels.keys()))]
    author = get_author_by_id(author_id)
    if not author:
        return

    evidence = get_author_evidence(author_id)
    verified_facts = [e["claim_text"] for e in evidence if e["evidence_type"] == "verified_fact"]

    c1, c2 = st.columns(2)
    default_lang = author["language"] if author["language"] in DEFAULT_LANGUAGES else "English"
    outreach_lang = c1.selectbox("Outreach Language", DEFAULT_LANGUAGES, index=DEFAULT_LANGUAGES.index(default_lang))
    channel = c2.selectbox("Message Type", OUTREACH_CHANNELS, format_func=lambda k: OUTREACH_CHANNEL_LABELS[k])

    if st.button(f"Generate with `{GEMINI_MODEL}`", type="primary", disabled=not gem_ready):
        with st.spinner(f"Generating {OUTREACH_CHANNEL_LABELS[channel]} in {outreach_lang}..."):
            try:
                result = generate_structured_json(
                    build_outreach_prompt(author, OUTREACH_CHANNEL_LABELS[channel], outreach_lang, verified_facts),
                    MultilingualOutreachOutput,
                    temperature=0.45,
                )
                save_outreach_draft(
                    author_id,
                    channel,
                    outreach_lang,
                    result.get("subject", ""),
                    result.get("body", ""),
                    facts_used=result.get("facts_used", []),
                    personalization_note=result.get("personalization_note", ""),
                    insufficient_evidence=bool(result.get("insufficient_evidence")),
                    model_used=result.get("_model_used", GEMINI_MODEL),
                )
                if author["stage"] in ("Discovered", "Researched", "Qualified"):
                    update_author_stage(author_id, "Outreach Drafted", reason=f"Drafted via {GEMINI_MODEL}.")
                st.success(f"Draft generated via `{result.get('_model_used')}` (Status: Draft — not sent).")
                st.rerun()
            except GeminiServiceError as exc:
                st.error(str(exc))

    st.divider()
    drafts = get_outreach_drafts(author_id=author_id)
    if not drafts:
        st.caption("No drafts saved for this author yet.")
        return

    for d in drafts:
        with st.container(border=True):
            h1, h2, h3 = st.columns([2, 1, 1])
            h1.markdown(f"#### {OUTREACH_CHANNEL_LABELS.get(d['channel'], d['channel'])} · {d['language']}")
            h2.write(f"**Status:** `{d['status']}`")
            h3.caption(f"Model: `{d.get('model_used')}`")

            edited_subject = st.text_input("Subject", value=d.get("subject", ""), key=f"subj_{d['id']}")
            edited_body = st.text_area("Message Body", value=d.get("body", ""), height=180, key=f"body_{d['id']}")
            if d.get("facts_used"):
                st.markdown("**Facts Used:** " + " · ".join(d["facts_used"]))

            a1, a2, a3, a4 = st.columns(4)
            if a1.button("Save Edits", key=f"save_{d['id']}"):
                save_outreach_draft(
                    author_id, d["channel"], d["language"], edited_subject, edited_body,
                    facts_used=d.get("facts_used", []),
                    personalization_note=d.get("personalization_note", ""),
                    insufficient_evidence=bool(d.get("insufficient_evidence")),
                    model_used=d.get("model_used", "human-edited"),
                )
                st.rerun()
            if not d["is_approved"]:
                if a2.button("Approve Draft", key=f"approve_{d['id']}", type="primary"):
                    approve_outreach_draft(d["id"], approved_by="Human Reviewer")
                    st.rerun()
            else:
                a2.success("Approved")
            if d["is_approved"] and not d["is_sent"]:
                if a3.button("Mark as Sent (Confirmed)", key=f"sent_{d['id']}"):
                    mark_outreach_draft_sent(d["id"], actor="Human Reviewer")
                    st.rerun()
            elif d["is_sent"]:
                a3.info(f"Sent {d.get('sent_at')}")
            with a4:
                st.code(edited_body, language=None)
