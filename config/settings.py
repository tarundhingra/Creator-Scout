"""CreatorScout centralized configuration, model lock, and secret loading.

Gemini 3.5 Flash Lite (`gemini-3.5-flash-lite`) is the exclusive LLM used
across every AI-powered operation in this application. No fallback models
or alternative LLM providers are permitted.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

APP_NAME = "CreatorScout"
APP_SUBTITLE = "Author Acquisition & Activation OS"
APP_VERSION = "2.0.0"

# Mandatory, centralized, exclusive LLM configuration.
# Verified supported Google Gemini API model identifier for Gemini 3.5 Flash-Lite.
GEMINI_MODEL = "gemini-3.5-flash-lite"

DB_PATH = os.getenv("DB_PATH", str(BASE_DIR / "creator_scout.db"))

# Initial supported markets
DEFAULT_MARKETS = {
    "Germany": "German",
    "France": "French",
    "Mexico": "Spanish",
}

DEFAULT_LANGUAGES = ["English", "German", "French", "Spanish"]

DEFAULT_GENRES = [
    "Romance",
    "Thriller",
    "Fantasy",
    "Drama",
    "Sci-Fi",
    "Mystery",
    "Horror",
    "Young Adult",
    "Historical Fiction",
    "Urban Fiction",
]

AUTHOR_TYPES = [
    "Independent Serial Author",
    "Web Fiction Writer",
    "Self-Published Novelist",
    "Podcast / Audio Scriptwriter",
    "Community Storyteller",
    "Unknown",
]

DISCOVERY_CHANNELS = [
    "Tavily Web Search",
    "CSV Import",
    "Manual Entry",
    "Writing Community Referral",
    "Author Website",
    "Newsletter / Substack",
    "Authorized Partner",
]

# 10-stage Author CRM pipeline
PIPELINE_STAGES = [
    "Discovered",
    "Researched",
    "Qualified",
    "Outreach Drafted",
    "Outreach Sent",
    "Interested",
    "Registered",
    "First Publication",
    "Activated",
    "Not Interested",
]

# 5 explainable scoring criteria (default weights sum to exactly 100%)
SCORING_CRITERIA = [
    "serial_storytelling_experience",
    "genre_content_fit",
    "language_market_fit",
    "audience_community_engagement",
    "contactability",
]

DEFAULT_SCORING_WEIGHTS = {
    "serial_storytelling_experience": 30.0,
    "genre_content_fit": 25.0,
    "language_market_fit": 20.0,
    "audience_community_engagement": 15.0,
    "contactability": 10.0,
}

CRITERION_LABELS = {
    "serial_storytelling_experience": "Serial Storytelling Experience",
    "genre_content_fit": "Genre & Content Fit",
    "language_market_fit": "Language & Market Fit",
    "audience_community_engagement": "Audience & Community Engagement",
    "contactability": "Contactability",
}

CRITERION_DESCRIPTIONS = {
    "serial_storytelling_experience": (
        "Published serialized fiction, number of identifiable episodic works, "
        "multi-chapter installments, publishing consistency, and completion history."
    ),
    "genre_content_fit": (
        "Alignment between public writing samples/portfolio genres and target "
        "campaign genres. Never judges writing quality without evidence."
    ),
    "language_market_fit": (
        "Demonstrable writing in the target language and explicit public evidence "
        "of target-market relevance. Never infers country/language from names."
    ),
    "audience_community_engagement": (
        "Recent public publishing activity, reader interaction, engagement "
        "consistency, and public writing community participation."
    ),
    "contactability": (
        "Legitimate public professional contact route (official website, public "
        "business email, contact form, business profile, or authorized messaging)."
    ),
}

# Configurable priority thresholds and evidence coverage gate
DEFAULT_PRIORITY_THRESHOLDS = {
    "high": 80.0,
    "medium": 60.0,
}

MIN_EVIDENCE_COVERAGE_FOR_RANKING = 70.0
REQUIRED_CRITERIA_FOR_RANKING = [
    "genre_content_fit",
    "language_market_fit",
]

# Outreach types
OUTREACH_CHANNELS = [
    "initial_email",
    "linkedin_connection_request",
    "follow_up_message",
    "collaboration_intro",
    "onboarding_invitation",
]

OUTREACH_CHANNEL_LABELS = {
    "initial_email": "Personalized Initial Outreach (Email)",
    "linkedin_connection_request": "Short LinkedIn Connection Request",
    "follow_up_message": "Follow-up Message",
    "collaboration_intro": "Collaboration Introduction",
    "onboarding_invitation": "Author Onboarding Invitation",
}

# Community message categories
COMMUNITY_CATEGORIES = [
    "New author interest",
    "Onboarding question",
    "Publishing problem",
    "Monetization question",
    "Community discussion",
    "Complaint",
    "Inactive creator signal",
    "Escalation required",
]

# Onboarding trigger types
ONBOARDING_TRIGGERS = [
    "registered_profile_incomplete",
    "onboarding_complete_no_story",
    "started_publishing_now_inactive",
    "unanswered_author_question",
    "needs_onboarding_assistance",
]

ONBOARDING_TRIGGER_LABELS = {
    "registered_profile_incomplete": "Registered — Profile Incomplete",
    "onboarding_complete_no_story": "Onboarding Complete — No Story Published",
    "started_publishing_now_inactive": "Started Publishing — Now Inactive",
    "unanswered_author_question": "Question Asked — No Response",
    "needs_onboarding_assistance": "Needs Additional Onboarding Assistance",
}

_PLACEHOLDER_VALUES = {
    "your_gemini_api_key_here",
    "your_gemini_api_key",
    "your_tavily_api_key_here",
    "your_tavily_api_key",
    "your_api_key_here",
}


def _clean_secret(value: str) -> str:
    """Strip whitespace, surrounding quotes, and ignore placeholder values."""
    cleaned = (value or "").strip().strip('"').strip("'")
    if cleaned in _PLACEHOLDER_VALUES:
        return ""
    return cleaned


def get_api_key_and_source(
    key_name: str = "GEMINI_API_KEY",
    session_key: str = "gemini_api_key_override",
) -> tuple[str, str]:
    """Return (api_key, source_description) without ever logging or persisting keys."""
    try:
        import streamlit as st
        override = _clean_secret(st.session_state.get(session_key, ""))
        if override:
            return override, "Session override"
    except Exception:
        pass

    env_file = BASE_DIR / ".env"
    if env_file.exists():
        load_dotenv(env_file, override=False)
    env_val = _clean_secret(os.getenv(key_name, ""))
    if env_val:
        return env_val, ".env / environment"

    try:
        import streamlit as st
        if key_name in st.secrets:
            secret_val = _clean_secret(str(st.secrets[key_name]))
            if secret_val:
                return secret_val, "Streamlit secrets"
    except Exception:
        pass

    return "", "Not configured"


def get_gemini_api_key() -> str:
    """Return configured GEMINI_API_KEY."""
    key, _ = get_api_key_and_source("GEMINI_API_KEY", "gemini_api_key_override")
    return key


def get_tavily_api_key() -> str:
    """Return configured TAVILY_API_KEY."""
    key, _ = get_api_key_and_source("TAVILY_API_KEY", "tavily_api_key_override")
    return key


def get_gemini_model() -> str:
    """Always return the locked exclusive model ID (`gemini-3.5-flash-lite`)."""
    return GEMINI_MODEL
