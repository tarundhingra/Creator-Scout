"""Module F: Live Author Onboarding Guidance (Gemini 3.5 Flash Lite ONLY)."""

import pandas as pd
import streamlit as st

from config.settings import GEMINI_MODEL, ONBOARDING_TRIGGER_LABELS, ONBOARDING_TRIGGERS, get_gemini_api_key
from database.db import (
    get_all_authors,
    get_author_by_id,
    get_author_evidence,
    get_automation_rules,
    get_follow_up_tasks,
    save_automation_rule,
)
from prompts.ai_prompts import build_onboarding_guidance_prompt
from services.gemini_service import GeminiServiceError, OnboardingGuidanceOutput, generate_structured_json
from utils.helpers import format_author_label


def render_onboarding_automations() -> None:
    st.title("Author Onboarding")
    st.caption(
        f"Move qualified authors toward their first publication using real CRM state and `{GEMINI_MODEL}` guidance. "
        "No simulated registrations or publications."
    )

    gem_ready = bool(get_gemini_api_key())
    if not gem_ready:
        st.error(
            f"**GEMINI_API_KEY is required** for AI onboarding guidance (`{GEMINI_MODEL}`)."
        )

    tab_guide, tab_rules = st.tabs(["Personalized Onboarding Guidance", "Follow-up Workflow Rules"])

    with tab_guide:
        authors = get_all_authors()
        if not authors:
            st.info("No authors in CRM yet. Add authors in **Author Discovery**.")
        else:
            labels = {format_author_label(a): a["id"] for a in authors}
            author_id = labels[st.selectbox("Select Author", list(labels.keys()))]
            author = get_author_by_id(author_id)
            ev = get_author_evidence(author_id)
            missing_info = [e["claim_text"] for e in ev if e["evidence_type"] == "missing_info"]
            tasks = [t for t in get_follow_up_tasks(author_id=author_id) if t["status"] == "Open"]

            st.write(f"**Current Stage:** `{author['stage']}` · **Open Follow-up Tasks:** {len(tasks)} · **Missing Info Items:** {len(missing_info)}")

            if st.button(f"Generate Onboarding Plan with `{GEMINI_MODEL}`", type="primary", disabled=not gem_ready):
                with st.spinner(f"Calling `{GEMINI_MODEL}`..."):
                    try:
                        res = generate_structured_json(
                            build_onboarding_guidance_prompt(author, missing_info, tasks),
                            OnboardingGuidanceOutput,
                        )
                        st.session_state[f"onboard_plan_{author_id}"] = res
                    except GeminiServiceError as exc:
                        st.error(str(exc))

            plan = st.session_state.get(f"onboard_plan_{author_id}")
            if plan:
                st.success(f"Generated via `{plan.get('_model_used')}`")
                st.markdown("**Personalized Checklist**")
                for item in plan.get("checklist_items", []):
                    st.markdown(f"- [ ] {item}")
                if plan.get("follow_up_recommendation"):
                    st.write(f"**Follow-up Recommendation:** {plan['follow_up_recommendation']}")
                if plan.get("draft_message"):
                    st.text_area("Follow-up Draft (Review Before Sending)", value=plan["draft_message"], height=130)
                if plan.get("risk_note"):
                    st.warning(plan["risk_note"])

    with tab_rules:
        rules = get_automation_rules()
        if rules:
            st.dataframe(
                pd.DataFrame([
                    {
                        "Name": r["name"],
                        "Trigger": ONBOARDING_TRIGGER_LABELS.get(r["trigger_condition"], r["trigger_condition"]),
                        "Delay (h)": r["delay_hours"],
                        "Owner": r["responsible_member"],
                        "Escalation": r["escalation_condition"],
                    }
                    for r in rules
                ]),
                use_container_width=True,
                hide_index=True,
            )
        with st.expander("Add Follow-up Rule", expanded=not bool(rules)):
            with st.form("new_rule_form"):
                r_name = st.text_input("Rule Name")
                r_trigger = st.selectbox("Trigger", ONBOARDING_TRIGGERS, format_func=lambda k: ONBOARDING_TRIGGER_LABELS[k])
                r_delay = st.number_input("Delay (Hours)", 1, 720, 48)
                r_owner = st.text_input("Owner", value="Onboarding Lead")
                r_esc = st.text_input("Escalation Condition")
                r_msg = st.text_area("Reminder Message Template")
                if st.form_submit_button("Save Rule", type="primary") and r_name.strip() and r_msg.strip():
                    save_automation_rule({
                        "name": r_name,
                        "trigger_condition": r_trigger,
                        "delay_hours": r_delay,
                        "reminder_type": "In-App Reminder",
                        "responsible_member": r_owner,
                        "escalation_condition": r_esc,
                        "reminder_message": r_msg,
                        "is_enabled": True,
                    })
                    st.success("Rule saved.")
                    st.rerun()
