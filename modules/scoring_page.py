"""Module C: Live Author Scoring (Gemini 3.5 Flash Lite + Python Weighted Math)."""

import pandas as pd
import plotly.express as px
import streamlit as st

from config.settings import (
    CRITERION_DESCRIPTIONS,
    CRITERION_LABELS,
    GEMINI_MODEL,
    SCORING_CRITERIA,
    get_gemini_api_key,
)
from database.db import (
    apply_human_score_override,
    create_scoring_config_version,
    get_active_scoring_config,
    get_all_authors,
    get_all_scoring_configs,
    get_author_by_id,
    get_author_evidence,
    get_author_score_history,
    get_latest_author_score,
    save_author_score,
)
from prompts.ai_prompts import build_scoring_prompt
from services.gemini_service import AuthorScoringOutput, GeminiServiceError, generate_structured_json
from services.scoring_engine import build_evaluation_report, calculate_author_score, validate_weights
from utils.helpers import format_author_label


def render_scoring_page() -> None:
    st.title("Author Scoring")
    st.caption(
        f"`{GEMINI_MODEL}` evaluates criterion evidence only — Python independently calculates final weighted scores and evidence coverage."
    )

    gem_ready = bool(get_gemini_api_key())
    if not gem_ready:
        st.error(
            f"**GEMINI_API_KEY is required** for live scoring with `{GEMINI_MODEL}`. "
            "No mock or heuristic fallback scores are generated."
        )

    active_cfg = get_active_scoring_config()
    authors = get_all_authors()

    tab_inspect, tab_config, tab_eval = st.tabs([
        "Score & Explainability",
        "Scoring Weights & Versions",
        "Evaluation Report",
    ])

    with tab_inspect:
        if not authors:
            st.info("No authors in CRM yet. Add authors in **Author Discovery**.")
        else:
            labels = {format_author_label(a): a["id"] for a in authors}
            author_id = labels[st.selectbox("Select Author", list(labels.keys()))]
            author = get_author_by_id(author_id)
            latest_score = get_latest_author_score(author_id)

            if st.button(f"Evaluate Author with `{GEMINI_MODEL}`", type="primary", disabled=not gem_ready):
                evidence = get_author_evidence(author_id)
                verified_facts = [e["claim_text"] for e in evidence if e["evidence_type"] == "verified_fact"]
                target = st.session_state.get("campaign_target", {})
                target_country = target.get("country") or (author["country"] if author["country"] != "Unknown" else "")
                target_lang = target.get("language") or (author["language"] if author["language"] != "Unknown" else "")
                target_genres = [target["genre"]] if target.get("genre") else ["Romance", "Thriller", "Fantasy", "Drama", "Mystery", "Sci-Fi"]

                with st.spinner(f"Evaluating criterion evidence with `{GEMINI_MODEL}`..."):
                    try:
                        raw = generate_structured_json(
                            build_scoring_prompt(author, verified_facts, target_country, target_lang, target_genres),
                            AuthorScoringOutput,
                        )
                        c_scores = {k: raw[k]["score"] for k in SCORING_CRITERIA}
                        c_reasons = {k: raw[k]["reason"] for k in SCORING_CRITERIA}
                        c_sources = {k: raw[k].get("source_url", "") for k in SCORING_CRITERIA}
                        calc = calculate_author_score(
                            c_scores,
                            weights=active_cfg["weights"],
                            high_threshold=active_cfg["high_threshold"],
                            medium_threshold=active_cfg["medium_threshold"],
                            min_evidence_coverage=active_cfg["min_evidence_coverage"],
                        )
                        save_author_score(author_id, {
                            "config_id": active_cfg["id"],
                            "config_version": active_cfg["version_name"],
                            "weights": active_cfg["weights"],
                            "criterion_scores": calc["criterion_scores"],
                            "criterion_reasons": c_reasons,
                            "criterion_sources": c_sources,
                            "missing_info": raw.get("missing_information", []),
                            "final_score": calc["final_score"],
                            "evidence_coverage": calc["evidence_coverage"],
                            "is_provisional": calc["is_provisional"],
                            "ranking_eligible": calc["ranking_eligible"],
                            "confidence_assessment": calc["confidence_assessment"],
                            "priority_category": calc["priority_category"],
                            "recommended_next_action": raw.get("recommended_next_action", ""),
                            "model_used": raw.get("_model_used", GEMINI_MODEL),
                        })
                        st.success(f"Scored via `{raw.get('_model_used')}`: {calc['final_score']} ({calc['evidence_coverage']}% coverage).")
                        st.rerun()
                    except GeminiServiceError as exc:
                        st.error(str(exc))

            if latest_score:
                st.divider()
                eff_score = latest_score["override_score"] if latest_score.get("override_score") is not None else latest_score.get("final_score")
                eff_prio = latest_score.get("override_priority") or latest_score.get("priority_category")
                k1, k2, k3, k4, k5 = st.columns(5)
                k1.metric("Final Score", f"{eff_score:.1f}/100" if eff_score is not None else "Unknown")
                k2.metric("Evidence Coverage", f"{latest_score['evidence_coverage']:.0f}%")
                k3.metric("Priority", eff_prio)
                k4.metric("Confidence", latest_score.get("confidence_assessment", "Unknown"))
                k5.metric("Model", latest_score.get("model_used", GEMINI_MODEL))

                rows = []
                for key in SCORING_CRITERIA:
                    sc = latest_score["criterion_scores"].get(key)
                    wt = latest_score["weights"].get(key, 0)
                    contrib = round(sc * wt / 100.0, 2) if sc is not None else None
                    rows.append({
                        "Criterion": CRITERION_LABELS[key],
                        "Weight (%)": wt,
                        "Score (0-100)": sc if sc is not None else "Unknown",
                        "Weighted Contribution": contrib if contrib is not None else "Excluded (Unknown)",
                        "Reasoning": latest_score["criterion_reasons"].get(key, ""),
                        "Source URL": latest_score["criterion_sources"].get(key, ""),
                    })
                st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

                with st.expander("Manual Override / Mark Unsuitable (Mandatory Reason)"):
                    with st.form(f"override_{author_id}"):
                        ov_score = st.number_input("Override Score", 0.0, 100.0, float(eff_score or 50.0))
                        ov_prio = st.selectbox("Override Priority", ["High Priority", "Medium Priority", "Low Priority", "Unsuitable"])
                        ov_by = st.text_input("Reviewer Name", value="Growth Manager")
                        mark_unsuit = st.checkbox("Mark unsuitable")
                        ov_reason = st.text_area("Mandatory Reason")
                        if st.form_submit_button("Save Override"):
                            if not ov_reason.strip():
                                st.error("Reason is mandatory.")
                            else:
                                apply_human_score_override(author_id, ov_score, ov_prio, ov_reason, ov_by, mark_unsuit)
                                st.success("Override recorded.")
                                st.rerun()

                with st.expander("Historical Score Versions"):
                    st.dataframe(
                        pd.DataFrame([
                            {
                                "Created At": h["created_at"],
                                "Config Version": h["config_version"],
                                "Final Score": h["final_score"],
                                "Coverage (%)": h["evidence_coverage"],
                                "Priority": h["override_priority"] or h["priority_category"],
                                "Override Reason": h["override_reason"],
                            }
                            for h in get_author_score_history(author_id)
                        ]),
                        use_container_width=True,
                        hide_index=True,
                    )

    with tab_config:
        st.subheader(f"Active Configuration: {active_cfg['version_name']}")
        with st.form("scoring_config_form"):
            new_weights = {}
            for key in SCORING_CRITERIA:
                c1, c2 = st.columns([2, 1])
                c1.markdown(f"**{CRITERION_LABELS[key]}**  \n*{CRITERION_DESCRIPTIONS[key]}*")
                new_weights[key] = c2.number_input(
                    f"Weight {key}", 0.0, 100.0, float(active_cfg["weights"].get(key, 0.0)),
                    step=1.0, label_visibility="collapsed",
                )
            t1, t2, t3 = st.columns(3)
            high_th = t1.number_input("High Threshold", 0.0, 100.0, float(active_cfg["high_threshold"]))
            med_th = t2.number_input("Medium Threshold", 0.0, 100.0, float(active_cfg["medium_threshold"]))
            min_cov = t3.number_input("Min Coverage (%)", 0.0, 100.0, float(active_cfg["min_evidence_coverage"]))
            ver_name = st.text_input("Version Label")
            ver_notes = st.text_input("Notes")
            if st.form_submit_button("Save New Scoring Version", type="primary"):
                ok, msg = validate_weights(new_weights)
                if not ok:
                    st.error(msg)
                else:
                    create_scoring_config_version(new_weights, ver_name, high_th, med_th, min_cov, ver_notes)
                    st.success("New version saved.")
                    st.rerun()

        if authors and st.button("Recalculate All Scored Authors (Python Math Only)"):
            count = 0
            for a in authors:
                prev = get_latest_author_score(a["id"])
                if not prev:
                    continue
                calc = calculate_author_score(
                    prev["criterion_scores"], active_cfg["weights"],
                    active_cfg["high_threshold"], active_cfg["medium_threshold"], active_cfg["min_evidence_coverage"],
                )
                save_author_score(a["id"], {
                    "config_id": active_cfg["id"],
                    "config_version": active_cfg["version_name"],
                    "weights": active_cfg["weights"],
                    "criterion_scores": calc["criterion_scores"],
                    "criterion_reasons": prev["criterion_reasons"],
                    "criterion_sources": prev["criterion_sources"],
                    "missing_info": prev["missing_info"],
                    "final_score": calc["final_score"],
                    "evidence_coverage": calc["evidence_coverage"],
                    "is_provisional": calc["is_provisional"],
                    "ranking_eligible": calc["ranking_eligible"],
                    "confidence_assessment": calc["confidence_assessment"],
                    "priority_category": calc["priority_category"],
                    "recommended_next_action": prev["recommended_next_action"],
                    "model_used": prev.get("model_used", GEMINI_MODEL),
                })
                count += 1
            st.success(f"Recalculated {count} author(s) under `{active_cfg['version_name']}`.")
            st.rerun()

        st.dataframe(
            pd.DataFrame([
                {
                    "Version": c["version_name"],
                    "Active": "Yes" if c["is_active"] else "No",
                    "High / Med": f"{c['high_threshold']:.0f} / {c['medium_threshold']:.0f}",
                    "Min Coverage": f"{c['min_evidence_coverage']:.0f}%",
                    "Created At": c["created_at"],
                }
                for c in get_all_scoring_configs()
            ]),
            use_container_width=True,
            hide_index=True,
        )

    with tab_eval:
        scored = [a for a in authors if a.get("final_score") is not None]
        if not scored:
            st.info("No scored authors yet.")
        else:
            rep = build_evaluation_report(scored)
            r1, r2, r3, r4 = st.columns(4)
            r1.metric("Scored", rep["total"])
            r2.metric("Ranking Eligible", rep["ranking_eligible"])
            r3.metric("Provisional", rep["provisional_count"])
            r4.metric("Avg Coverage", f"{rep['avg_coverage']:.1f}%")
            sdf = pd.DataFrame([
                {
                    "Author": a["author_name"],
                    "Final Score": a["override_score"] if a.get("override_score") is not None else a["final_score"],
                    "Coverage (%)": a["evidence_coverage"],
                    "Priority": a["override_priority"] or a["priority_category"],
                }
                for a in scored
            ])
            st.plotly_chart(px.scatter(sdf, x="Coverage (%)", y="Final Score", color="Priority", hover_data=["Author"]), use_container_width=True)
            st.dataframe(sdf, use_container_width=True, hide_index=True)
