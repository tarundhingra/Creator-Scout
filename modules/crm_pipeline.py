"""Module E: Author CRM & 10-Stage Acquisition Pipeline."""

import pandas as pd
import streamlit as st

from config.settings import PIPELINE_STAGES
from database.db import (
    add_communication_event,
    create_follow_up_task,
    get_all_authors,
    get_author_by_id,
    get_communication_events,
    get_follow_up_tasks,
    get_stage_history,
    update_author_fields,
    update_author_stage,
    update_follow_up_task_status,
)
from utils.helpers import format_author_label, stage_badge_color


def render_crm_pipeline() -> None:
    st.title("Author CRM & Pipeline")
    st.caption("10-stage acquisition & activation pipeline with Kanban/Table views, owners, follow-ups, and full activity history.")

    authors = get_all_authors()
    if not authors:
        st.info("No authors in CRM yet. Add authors in **Discover Authors** or load sample data in **Settings**.")
        return

    view_mode = st.radio("View Mode", ["Kanban Board", "Table View"], horizontal=True)

    if view_mode == "Kanban Board":
        # Show two rows of 5 stages for readability
        for row_stages in [PIPELINE_STAGES[:5], PIPELINE_STAGES[5:]]:
            cols = st.columns(5)
            for col, stage in zip(cols, row_stages):
                stage_authors = [a for a in authors if a.get("stage") == stage]
                color = stage_badge_color(stage)
                with col:
                    st.markdown(
                        f"<div style='border-top:3px solid {color}; padding:6px 4px; font-weight:600;'>"
                        f"{stage} ({len(stage_authors)})</div>",
                        unsafe_allow_html=True,
                    )
                    for a in stage_authors[:6]:
                        score = a.get("override_score") if a.get("override_score") is not None else a.get("final_score")
                        score_txt = f"{score:.0f}" if score is not None else "—"
                        with st.container(border=True):
                            st.markdown(f"**{a['author_name']}**")
                            st.caption(f"{a.get('country', 'Unknown')} · {a.get('genre', 'Unknown')} · Score: `{score_txt}`")
                            if a.get("owner") and a["owner"] != "Unassigned":
                                st.caption(f"Owner: {a['owner']}")
                    if len(stage_authors) > 6:
                        st.caption(f"+ {len(stage_authors) - 6} more")
    else:
        rows = []
        for a in authors:
            score = a.get("override_score") if a.get("override_score") is not None else a.get("final_score")
            rows.append({
                "ID": a["id"],
                "Author": a["author_name"],
                "Country": a["country"],
                "Language": a["language"],
                "Genre": a["genre"],
                "Stage": a["stage"],
                "Score": score,
                "Coverage %": a.get("evidence_coverage"),
                "Owner": a.get("owner"),
                "Channel": a.get("discovery_channel"),
                "Follow-Up": a.get("follow_up_date"),
                "Sent Outreach": a.get("outreach_sent_count", 0),
                "Acq. Cost": a.get("acquisition_cost"),
                "Sample": "Yes" if a.get("is_sample") else "No",
            })
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    st.divider()
    st.subheader("Manage Selected Author")
    labels = {format_author_label(a): a["id"] for a in authors}
    sel = st.selectbox("Author", list(labels.keys()), key="crm_author_select")
    author_id = labels[sel]
    author = get_author_by_id(author_id)
    if not author:
        return

    left, right = st.columns([1.1, 1])
    with left:
        with st.form(f"crm_update_{author_id}"):
            c1, c2 = st.columns(2)
            new_stage = c1.selectbox(
                "Pipeline Stage",
                PIPELINE_STAGES,
                index=PIPELINE_STAGES.index(author["stage"]) if author["stage"] in PIPELINE_STAGES else 0,
            )
            owner = c2.text_input("Assigned Owner", value=author.get("owner", "Unassigned"))
            follow_up = c1.text_input("Follow-up Date (YYYY-MM-DD)", value=author.get("follow_up_date", ""))
            acq_source = c2.text_input("Acquisition Source", value=author.get("acquisition_source", ""))
            referral = c1.text_input("Referral Info", value=author.get("referral_info", ""))
            acq_cost_str = c2.text_input("Actual Acquisition Cost (USD)", value="" if author.get("acquisition_cost") is None else str(author["acquisition_cost"]))
            rejection_reason = st.text_input("Rejection Reason (if Not Interested)", value=author.get("rejection_reason", ""))
            notes = st.text_area("Notes", value=author.get("notes", ""), height=90)
            stage_note = st.text_input("Stage Transition Note", value="")

            if st.form_submit_button("Save CRM Changes", type="primary"):
                acq_cost = None
                if acq_cost_str.strip():
                    try:
                        acq_cost = float(acq_cost_str.strip())
                    except ValueError:
                        st.error("Acquisition cost must be numeric.")
                        st.stop()
                update_author_fields(author_id, {
                    "owner": owner,
                    "follow_up_date": follow_up,
                    "acquisition_source": acq_source,
                    "referral_info": referral,
                    "notes": notes,
                    "rejection_reason": rejection_reason,
                    "acquisition_cost": acq_cost,
                })
                if new_stage != author["stage"]:
                    update_author_stage(author_id, new_stage, reason=stage_note, rejection_reason=rejection_reason)
                st.success("CRM record updated.")
                st.rerun()

        with st.expander("Log Communication Event"):
            with st.form(f"comm_form_{author_id}"):
                cc1, cc2 = st.columns(2)
                comm_ch = cc1.selectbox("Channel", ["cold_email", "linkedin_inmail", "social_dm", "call", "discord"])
                comm_dir = cc2.selectbox("Direction", ["outbound", "inbound"])
                comm_sum = st.text_input("Summary")
                comm_det = st.text_area("Details", height=70)
                if st.form_submit_button("Log Event"):
                    if comm_sum.strip():
                        add_communication_event(author_id, comm_ch, comm_dir, comm_sum, comm_det)
                        st.success("Communication event logged.")
                        st.rerun()

    with right:
        st.markdown("#### Follow-up Tasks")
        tasks = get_follow_up_tasks(author_id=author_id)
        for t in tasks:
            tc1, tc2 = st.columns([3, 1])
            tc1.write(f"**{t['task_title']}** — Due: `{t.get('due_date') or '—'}` ({t['status']})")
            if t["status"] == "Open" and tc2.button("Done", key=f"done_task_{t['id']}"):
                update_follow_up_task_status(t["id"], "Done")
                st.rerun()

        with st.form(f"task_form_{author_id}"):
            t_title = st.text_input("New Follow-up Task")
            t_due = st.text_input("Due Date (YYYY-MM-DD)")
            if st.form_submit_button("Add Task") and t_title.strip():
                create_follow_up_task(author_id, t_title, due_date=t_due, assigned_to=author.get("owner", "Unassigned"))
                st.rerun()

        st.markdown("#### Complete Activity Timeline")
        stage_hist = get_stage_history(author_id=author_id)
        comm_hist = get_communication_events(author_id)
        timeline = []
        for h in stage_hist:
            timeline.append({"Time": h["changed_at"], "Type": "Stage", "Detail": f"{h['from_stage'] or 'Start'} → {h['to_stage']} ({h['reason']})"})
        for c in comm_hist:
            timeline.append({"Time": c["event_at"], "Type": f"Comm ({c['direction']})", "Detail": f"{c['channel']}: {c['summary']}"})
        if timeline:
            st.dataframe(pd.DataFrame(sorted(timeline, key=lambda x: x["Time"], reverse=True)), use_container_width=True, hide_index=True)
        else:
            st.caption("No timeline events yet.")
