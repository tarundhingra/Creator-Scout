# CreatorScout — Live AI Author Acquisition & Activation OS

A live, zero-demo AI growth operations platform built for discovering, researching, qualifying, acquiring, and activating fiction authors in Europe and LATAM (Germany/German, France/French, Mexico/Spanish).

> **Exclusive LLM:** Every AI-powered operation uses **Gemini 3.5 Flash Lite** (`gemini-3.5-flash-lite`) via the official `google-genai` SDK. No fallback models, alternative LLM providers, demo data, or mock responses exist.

## Required API Keys

- `GEMINI_API_KEY` — Required for all AI operations (discovery extraction, author research, criterion scoring, multilingual outreach, onboarding guidance, community triage, growth insights).
- `TAVILY_API_KEY` — Required for live web search author discovery.

Never commit `.env` or `.streamlit/secrets.toml` to GitHub.

## Local Setup

1. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
2. Create a `.env` file in the project root (copy `.env.example`):
   ```env
   GEMINI_API_KEY=your_gemini_api_key
   TAVILY_API_KEY=your_tavily_api_key
   ```
3. Run the app:
   ```powershell
   python -m streamlit run app.py
   ```
4. Run automated tests:
   ```powershell
   python -m pytest -v tests/test_creator_scout.py
   ```

## Streamlit Community Cloud Secrets

Under **App Settings → Secrets**, add:

```toml
GEMINI_API_KEY = "your_gemini_api_key"
TAVILY_API_KEY = "your_tavily_api_key"
```

## Architecture Highlights

- **Centralized model lock:** `GEMINI_MODEL = "gemini-3.5-flash-lite"` in [config/settings.py](config/settings.py), enforced by [services/gemini_service.py](services/gemini_service.py).
- **Deterministic Python scoring:** Gemini evaluates criterion evidence only (returning `null` when evidence is missing). Python independently computes weighted final scores, evidence coverage, provisional flags, and priority tiers in [services/scoring_engine.py](services/scoring_engine.py).
- **Starts empty:** No synthetic authors, pre-populated CRM rows, or fake analytics. All metrics reflect real database records and confirmed user events.
