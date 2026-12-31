"""Shared validation, CSV normalization, and UI formatting helpers.

All mock/demo outreach and community classification functions have been removed.
Every AI generation requires a live call to Gemini 3.5 Flash Lite.
"""

from typing import Any, Dict, List, Tuple

import pandas as pd

REQUIRED_AUTHOR_CSV_COLUMNS = ["Author Name", "Country", "Language", "Genre"]
OPTIONAL_AUTHOR_CSV_COLUMNS = [
    "Portfolio URL",
    "Website URL",
    "Public Professional Contact URL",
    "Community Profile URL",
    "Author Type",
    "Serial Works Count",
    "Publishing Activity",
    "Published Works",
    "Reader Engagement Signals",
    "Community Presence",
    "Public Contact Route",
    "Notes",
]

AUTHOR_COLUMN_ALIASES = {
    "author name": "Author Name",
    "author_name": "Author Name",
    "name": "Author Name",
    "country": "Country",
    "market": "Country",
    "language": "Language",
    "writing language": "Language",
    "genre": "Genre",
    "primary genre": "Genre",
    "portfolio url": "Portfolio URL",
    "portfolio_url": "Portfolio URL",
    "portfolio": "Portfolio URL",
    "website url": "Website URL",
    "website_url": "Website URL",
    "website": "Website URL",
    "public professional contact url": "Public Professional Contact URL",
    "contact url": "Public Professional Contact URL",
    "contact_url": "Public Professional Contact URL",
    "community profile url": "Community Profile URL",
    "community_profile_url": "Community Profile URL",
    "author type": "Author Type",
    "author_type": "Author Type",
    "serial works count": "Serial Works Count",
    "serial_works_count": "Serial Works Count",
    "publishing activity": "Publishing Activity",
    "publishing_activity": "Publishing Activity",
    "published works": "Published Works",
    "published_works": "Published Works",
    "reader engagement signals": "Reader Engagement Signals",
    "reader_engagement_signals": "Reader Engagement Signals",
    "community presence": "Community Presence",
    "community_presence": "Community Presence",
    "public contact route": "Public Contact Route",
    "public_contact_route": "Public Contact Route",
    "notes": "Notes",
}


def standardize_authors_dataframe(df: pd.DataFrame) -> Tuple[pd.DataFrame, List[str]]:
    """Normalize CSV column headers and validate required author columns."""
    errors: List[str] = []
    if df is None or df.empty:
        return pd.DataFrame(), ["Uploaded CSV file is empty."]

    renamed = {}
    for col in df.columns:
        key = str(col).strip().lower()
        renamed[col] = AUTHOR_COLUMN_ALIASES.get(key, str(col).strip())

    df = df.rename(columns=renamed)
    missing = [col for col in REQUIRED_AUTHOR_CSV_COLUMNS if col not in df.columns]
    if missing:
        errors.append(f"Missing required column(s): {', '.join(missing)}")
        return df, errors

    for col in REQUIRED_AUTHOR_CSV_COLUMNS + OPTIONAL_AUTHOR_CSV_COLUMNS:
        if col not in df.columns:
            df[col] = ""
        df[col] = df[col].fillna("").astype(str).str.strip()

    df = df[df["Author Name"] != ""].copy()
    if df.empty:
        errors.append("No valid rows found with a non-empty 'Author Name'.")
    return df, errors


def stage_badge_color(stage: str) -> str:
    palette = {
        "Discovered": "#64748B",
        "Researched": "#0EA5E9",
        "Qualified": "#6366F1",
        "Outreach Drafted": "#8B5CF6",
        "Outreach Sent": "#F59E0B",
        "Interested": "#14B8A6",
        "Registered": "#3B82F6",
        "First Publication": "#10B981",
        "Activated": "#16A34A",
        "Not Interested": "#EF4444",
    }
    return palette.get(stage, "#64748B")


def format_author_label(author: Dict[str, Any]) -> str:
    score = author.get("override_score") if author.get("override_score") is not None else author.get("final_score")
    score_str = f" | {score:.0f}/100" if score is not None else " | Unscored"
    cov = author.get("evidence_coverage")
    cov_str = f" ({cov:.0f}% cov)" if cov is not None else ""
    return f"{author['author_name']} — {author.get('country', 'Unknown')} · {author.get('genre', 'Unknown')} [{author.get('stage', 'Discovered')}{score_str}{cov_str}]"
