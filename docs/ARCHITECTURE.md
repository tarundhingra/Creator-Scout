# CreatorScout Architecture

CreatorScout evolves [GTM Pilot](https://github.com/tarundhingra/gtm-pilot) from a B2B outbound sales engine into an international **Author Acquisition & Activation OS** built for serialized fiction growth teams targeting Europe and LATAM.

## Reused Components from GTM Pilot

- `config/settings.py` secret loading (`env` -> `.env` -> `st.secrets` -> session override).
- `services/gemini_service.py` official `google-genai` SDK wrapper with Pydantic structured outputs and retry logic.
- `services/website_service.py` public HTML fetcher using `requests` + `BeautifulSoup` (hardened with `robots.txt` checks and rate limiting).
- Multi-page Streamlit sidebar layout, KPI tiles, Plotly visualizations, and human-in-the-loop outreach approval workflow.

## High-Level Data Flow

```text
Discover Authors (Manual / CSV / Public URL / Tavily)
        │
        ▼
Author Research (robots.txt-aware fetch + Gemini/Demo extraction)
        │  Separates: Verified Facts | AI Hypotheses | Missing/Unknown
        ▼
Qualification & Scoring (services/scoring_engine.py)
        │  LLM returns criterion evidence ONLY (null when missing)
        │  Python deterministically computes: Final Score + Evidence Coverage + Provisional Flag
        ▼
Multilingual Outreach Studio (EN / DE / FR / ES)
        │  Draft -> Human Edit -> Human Approve -> Confirmed Send
        ▼
10-Stage Author CRM (crm_stage_history + follow_up_tasks + communication_events)
        │
        ├── Onboarding Automations (P1 simulated rules & execution logs)
        ├── Community Copilot (P1 grounded FAQ triage & escalation)
        └── Growth Analytics (event-based funnel, stage velocity, CPA, CSV export)
```

## Database Schema (PostgreSQL-Ready SQLite)

14 normalized tables in `database/schema.sql`:
- `campaigns`, `scoring_configurations`, `authors`, `author_sources`, `author_evidence`
- `author_scores` (versioned history + human overrides)
- `outreach_drafts`, `communication_events`, `crm_stage_history`, `follow_up_tasks`
- `automation_rules`, `automation_execution_logs`, `community_messages`, `activity_logs`

To migrate to PostgreSQL, replace `sqlite3.connect` in `database/db.py` with a pooled `psycopg` connection and swap `INTEGER PRIMARY KEY AUTOINCREMENT` for `SERIAL PRIMARY KEY`.
