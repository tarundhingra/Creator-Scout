"""CreatorScout SQLite database layer with PostgreSQL-ready abstraction."""

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, unquote, urlencode, urlparse

from config.settings import (
    DB_PATH,
    DEFAULT_PRIORITY_THRESHOLDS,
    DEFAULT_SCORING_WEIGHTS,
    MIN_EVIDENCE_COVERAGE_FOR_RANKING,
    PIPELINE_STAGES,
)

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def normalize_name(name: str) -> str:
    """Normalize author name for duplicate detection."""
    return " ".join((name or "").strip().lower().split())


_TRACKING_PARAM_PREFIXES = ("utm_", "mtm_", "pk_")
_TRACKING_PARAM_NAMES = {
    "fbclid", "gclid", "msclkid", "dclid", "yclid",
    "mc_cid", "mc_eid", "igshid", "ref", "ref_src",
    "source", "si", "spm", "campaign", "ad_id",
}


def normalize_url_key(url: str) -> str:
    """
    Canonicalize an individual author profile URL for deduplication.
    - Lowercases scheme/host, strips www., strips default ports (:80, :443).
    - Decodes URL encoding and collapses duplicate path slashes.
    - Strips trailing slash and URL fragments (#...).
    - Strips tracking parameters (utm_*, fbclid, gclid, ref, etc.).
    - Preserves meaningful path segments and non-tracking query parameters (sorted).
    """
    raw = (url or "").strip()
    if not raw:
        return ""
    if not raw.startswith(("http://", "https://")):
        raw = f"https://{raw}"
    try:
        parsed = urlparse(raw)
        host = (parsed.netloc or "").lower()
        if host.endswith(":80"):
            host = host[:-3]
        elif host.endswith(":443"):
            host = host[:-4]
        if host.startswith("www."):
            host = host[4:]
        if not host:
            return ""

        decoded_path = unquote(parsed.path or "")
        # Collapse duplicate slashes while keeping meaningful segments intact
        segments = [seg for seg in decoded_path.split("/") if seg]
        path = ("/" + "/".join(segments)).lower() if segments else ""

        filtered_params = []
        for k, v in parse_qsl(parsed.query or "", keep_blank_values=False):
            kl = k.lower()
            if kl in _TRACKING_PARAM_NAMES or any(kl.startswith(p) for p in _TRACKING_PARAM_PREFIXES):
                continue
            filtered_params.append((kl, unquote(v).strip()))
        filtered_params.sort()
        query = urlencode(filtered_params)

        canonical = f"{host}{path}"
        if query:
            canonical = f"{canonical}?{query}"
        return canonical
    except Exception:
        return ""


def normalize_domain(url: str) -> str:
    """Extract normalized domain host from a URL (informational only — NEVER used as a dedupe key)."""
    raw = (url or "").strip().lower()
    if not raw:
        return ""
    if not raw.startswith(("http://", "https://")):
        raw = f"https://{raw}"
    try:
        parsed = urlparse(raw)
        host = (parsed.netloc or "").split(":")[0]
        if host.startswith("www."):
            host = host[4:]
        return host
    except Exception:
        return ""


def extract_platform_name(url: str = "", explicit_platform: str = "") -> str:
    """Return normalized platform identifier from explicit value or URL host."""
    if (explicit_platform or "").strip():
        return " ".join(explicit_platform.strip().lower().split())
    return normalize_domain(url)


def get_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Return a SQLite connection with foreign keys enabled."""
    target = db_path or DB_PATH
    conn = sqlite3.connect(target, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def _migrate_existing_schema(conn: sqlite3.Connection) -> None:
    """Safely add new author-level identity columns and indexes to existing databases."""
    author_cols = {r["name"] for r in conn.execute("PRAGMA table_info(authors)").fetchall()}
    for col_name, col_def in [
        ("platform_name", "TEXT DEFAULT ''"),
        ("potential_duplicate_flag", "INTEGER NOT NULL DEFAULT 0"),
        ("duplicate_review_note", "TEXT DEFAULT ''"),
    ]:
        if col_name not in author_cols:
            conn.execute(f"ALTER TABLE authors ADD COLUMN {col_name} {col_def};")

    source_cols = {r["name"] for r in conn.execute("PRAGMA table_info(author_sources)").fetchall()}
    for col_name, col_def in [
        ("normalized_source_url", "TEXT DEFAULT ''"),
        ("website_domain", "TEXT DEFAULT ''"),
        ("platform_name", "TEXT DEFAULT ''"),
    ]:
        if col_name not in source_cols:
            conn.execute(f"ALTER TABLE author_sources ADD COLUMN {col_name} {col_def};")

    # Backfill platform_name & source metadata where missing (non-destructive)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_authors_platform ON authors(platform_name);")
    # Drop old overly-strict URL-only unique index so multiple authors from one directory/list page can coexist
    conn.execute("DROP INDEX IF EXISTS uq_authors_portfolio_url;")
    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_authors_platform_profile
            ON authors(LOWER(platform_name), LOWER(profile_identifier))
            WHERE platform_name != '' AND profile_identifier != '';
        """
    )
    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_authors_portfolio_name
            ON authors(normalized_portfolio_url, normalized_name)
            WHERE normalized_portfolio_url != '';
        """
    )


def init_db(db_path: Optional[str] = None) -> None:
    """Initialize all tables, run safe migrations, and ensure a default v1 scoring config exists."""
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    with get_connection(db_path) as conn:
        # Run executescript only when core table is missing, otherwise migrate safely first
        existing = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='authors'"
        ).fetchone()
        if not existing:
            conn.executescript(schema_sql)
        else:
            _migrate_existing_schema(conn)
            conn.executescript(schema_sql)
        row = conn.execute("SELECT id FROM scoring_configurations LIMIT 1").fetchone()
        if not row:
            conn.execute(
                """
                INSERT INTO scoring_configurations (
                    version_name, version_number, weights_json,
                    high_threshold, medium_threshold, min_evidence_coverage,
                    notes, created_by, is_active, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    "v1 — Initial Rubric",
                    1,
                    json.dumps(DEFAULT_SCORING_WEIGHTS),
                    DEFAULT_PRIORITY_THRESHOLDS["high"],
                    DEFAULT_PRIORITY_THRESHOLDS["medium"],
                    MIN_EVIDENCE_COVERAGE_FOR_RANKING,
                    "Default weights: Serial 30%, Genre 25%, Language/Market 20%, Audience 15%, Contactability 10%.",
                    "System",
                    utc_now_iso(),
                ),
            )
        conn.commit()


def log_activity(
    entity_type: str,
    action: str,
    details: str = "",
    entity_id: Optional[int] = None,
    actor: str = "Growth Team",
    db_path: Optional[str] = None,
) -> None:
    """Insert an audit entry into activity_logs."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO activity_logs (entity_type, entity_id, action, details, actor, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (entity_type, entity_id, action, details, actor, utc_now_iso()),
        )
        conn.commit()


def get_activity_logs(
    entity_type: Optional[str] = None,
    entity_id: Optional[int] = None,
    limit: int = 100,
    db_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Retrieve activity logs with optional filtering."""
    clauses = []
    params: List[Any] = []
    if entity_type:
        clauses.append("entity_type = ?")
        params.append(entity_type)
    if entity_id is not None:
        clauses.append("entity_id = ?")
        params.append(entity_id)
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM activity_logs {where_sql} ORDER BY created_at DESC, id DESC LIMIT ?",
            params,
        ).fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Scoring Configurations (versioned)
# ---------------------------------------------------------------------------

def _deserialize_scoring_config(row: sqlite3.Row) -> Dict[str, Any]:
    data = dict(row)
    try:
        data["weights"] = json.loads(data.get("weights_json") or "{}")
    except json.JSONDecodeError:
        data["weights"] = dict(DEFAULT_SCORING_WEIGHTS)
    return data


def get_active_scoring_config(db_path: Optional[str] = None) -> Dict[str, Any]:
    """Return the active scoring configuration version."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM scoring_configurations WHERE is_active = 1 ORDER BY version_number DESC LIMIT 1"
        ).fetchone()
        if not row:
            init_db(db_path=db_path)
            row = conn.execute(
                "SELECT * FROM scoring_configurations ORDER BY version_number DESC LIMIT 1"
            ).fetchone()
        return _deserialize_scoring_config(row)


def get_all_scoring_configs(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    """Return all scoring configuration versions newest first."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM scoring_configurations ORDER BY version_number DESC, id DESC"
        ).fetchall()
        return [_deserialize_scoring_config(r) for r in rows]


def create_scoring_config_version(
    weights: Dict[str, float],
    version_name: str = "",
    high_threshold: float = 80.0,
    medium_threshold: float = 60.0,
    min_evidence_coverage: float = 70.0,
    notes: str = "",
    created_by: str = "Growth Manager",
    db_path: Optional[str] = None,
) -> int:
    """Create a new active scoring configuration version while retaining older versions."""
    total = round(sum(float(v) for v in weights.values()), 4)
    if abs(total - 100.0) > 1e-3:
        raise ValueError(f"Scoring weights must total exactly 100% (got {total}%).")

    now = utc_now_iso()
    with get_connection(db_path) as conn:
        max_ver = conn.execute("SELECT COALESCE(MAX(version_number), 0) FROM scoring_configurations").fetchone()[0]
        next_ver = int(max_ver) + 1
        label = version_name.strip() or f"v{next_ver} — Custom Rubric"
        conn.execute("UPDATE scoring_configurations SET is_active = 0")
        cur = conn.execute(
            """
            INSERT INTO scoring_configurations (
                version_name, version_number, weights_json,
                high_threshold, medium_threshold, min_evidence_coverage,
                notes, created_by, is_active, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                label,
                next_ver,
                json.dumps({k: float(v) for k, v in weights.items()}),
                float(high_threshold),
                float(medium_threshold),
                float(min_evidence_coverage),
                notes.strip(),
                created_by,
                now,
            ),
        )
        config_id = int(cur.lastrowid)
        conn.execute(
            """
            INSERT INTO activity_logs (entity_type, entity_id, action, details, actor, created_at)
            VALUES ('scoring', ?, 'Scoring Config Created', ?, ?, ?)
            """,
            (config_id, f"Activated {label} (weights={weights})", created_by, now),
        )
        conn.commit()
        return config_id


# ---------------------------------------------------------------------------
# Campaigns
# ---------------------------------------------------------------------------

def create_campaign(data: Dict[str, Any], db_path: Optional[str] = None) -> int:
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO campaigns (
                name, target_country, target_language, target_genres_json,
                description, budget_amount, currency, is_active, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                data["name"].strip(),
                data["target_country"].strip(),
                data["target_language"].strip(),
                json.dumps(data.get("target_genres", [])),
                data.get("description", ""),
                data.get("budget_amount"),
                data.get("currency", "USD"),
                now,
                now,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def get_campaigns(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT * FROM campaigns ORDER BY id DESC").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["target_genres"] = json.loads(d.get("target_genres_json") or "[]")
            except json.JSONDecodeError:
                d["target_genres"] = []
            out.append(d)
        return out


# ---------------------------------------------------------------------------
# Authors & Duplicate Detection
# ---------------------------------------------------------------------------

def find_duplicate_author(
    author_name: str,
    portfolio_url: str = "",
    website_url: str = "",
    profile_identifier: str = "",
    platform_name: str = "",
    country: str = "",
    language: str = "",
    db_path: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    Identify an existing author using strict author-level identity hierarchy.

    Hierarchy:
    1. Platform + platform-specific author ID (`platform_name` + `profile_identifier`).
    2. Canonical individual author profile URL (`normalized_portfolio_url`).
    3. Author name + platform (only when both records lack conflicting profile URL/ID).
    4. Author name + country + primary language (only when platform & profile URL/ID
       are unavailable on both sides).

    NEVER matches solely on website domain, root website URL, platform name,
    country, language, genre, or bare author name.
    """
    n_name = normalize_name(author_name)
    n_portfolio = normalize_url_key(portfolio_url)
    n_profile = (profile_identifier or "").strip().lower()
    n_platform = extract_platform_name(portfolio_url or website_url, platform_name)
    n_country = (country or "").strip().lower()
    n_lang = (language or "").strip().lower()

    with get_connection(db_path) as conn:
        # Tier 1: Platform-specific author ID (+ platform)
        if n_platform and n_profile:
            row = conn.execute(
                """
                SELECT * FROM authors
                WHERE LOWER(platform_name) = ? AND LOWER(profile_identifier) = ?
                LIMIT 1
                """,
                (n_platform, n_profile),
            ).fetchone()
            if row:
                return dict(row)

        # Tier 2: Canonical author profile URL
        # If multiple DIFFERENT authors are listed on the same directory/list page URL,
        # require normalized_name to match so they are NOT wrongly collapsed into one record.
        if n_portfolio:
            if n_name:
                row = conn.execute(
                    """
                    SELECT * FROM authors
                    WHERE normalized_portfolio_url = ?
                      AND normalized_portfolio_url != ''
                      AND normalized_name = ?
                    LIMIT 1
                    """,
                    (n_portfolio, n_name),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT * FROM authors
                    WHERE normalized_portfolio_url = ? AND normalized_portfolio_url != ''
                    LIMIT 1
                    """,
                    (n_portfolio,),
                ).fetchone()
            if row:
                return dict(row)

        # Tier 3: Normalized author name + platform (only if no conflicting profile URL/ID)
        if n_name and n_platform and not n_portfolio and not n_profile:
            row = conn.execute(
                """
                SELECT * FROM authors
                WHERE normalized_name = ?
                  AND LOWER(platform_name) = ?
                  AND normalized_portfolio_url = ''
                  AND profile_identifier = ''
                LIMIT 1
                """,
                (n_name, n_platform),
            ).fetchone()
            if row:
                return dict(row)

        # Tier 4: Fallback — author name + country + language (only when platform/URL/ID unavailable)
        if (
            n_name
            and n_country and n_country != "unknown"
            and n_lang and n_lang != "unknown"
            and not n_platform
            and not n_portfolio
            and not n_profile
        ):
            row = conn.execute(
                """
                SELECT * FROM authors
                WHERE normalized_name = ?
                  AND LOWER(country) = ?
                  AND LOWER(language) = ?
                  AND platform_name = ''
                  AND normalized_portfolio_url = ''
                  AND profile_identifier = ''
                LIMIT 1
                """,
                (n_name, n_country, n_lang),
            ).fetchone()
            if row:
                return dict(row)

    return None


def find_potential_name_conflicts(
    author_name: str,
    exclude_author_id: Optional[int] = None,
    db_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Find other authors sharing the same normalized name for manual duplicate review."""
    n_name = normalize_name(author_name)
    if not n_name:
        return []
    with get_connection(db_path) as conn:
        if exclude_author_id is not None:
            rows = conn.execute(
                "SELECT id, author_name, platform_name, portfolio_url FROM authors WHERE normalized_name = ? AND id != ?",
                (n_name, exclude_author_id),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, author_name, platform_name, portfolio_url FROM authors WHERE normalized_name = ?",
                (n_name,),
            ).fetchall()
        return [dict(r) for r in rows]


def create_author(
    data: Dict[str, Any],
    is_sample: bool = False,
    actor: str = "Growth Team",
    db_path: Optional[str] = None,
) -> Optional[int]:
    """Insert a new author if not a duplicate under author-level identity rules."""
    author_name = (data.get("author_name") or "").strip()
    if not author_name:
        return None

    portfolio_url = (data.get("portfolio_url") or "").strip()
    website_url = (data.get("website_url") or "").strip()
    profile_id = (data.get("profile_identifier") or "").strip()
    platform_name = extract_platform_name(portfolio_url or website_url, data.get("platform_name", ""))
    country = (data.get("country") or "Unknown").strip() or "Unknown"
    language = (data.get("language") or "Unknown").strip() or "Unknown"

    if find_duplicate_author(
        author_name,
        portfolio_url=portfolio_url,
        website_url=website_url,
        profile_identifier=profile_id,
        platform_name=platform_name,
        country=country,
        language=language,
        db_path=db_path,
    ):
        return None

    # Flag similar/identical names with different profiles for manual review (do NOT merge!)
    conflicts = find_potential_name_conflicts(author_name, db_path=db_path)
    dup_flag = 1 if conflicts else 0
    dup_note = (
        "Potential duplicate name on a different profile/platform — manual review recommended: "
        + ", ".join(f"ID {c['id']} ({c['portfolio_url'] or c['platform_name'] or 'no URL'})" for c in conflicts[:3])
        if conflicts
        else ""
    )

    now = data.get("created_at") or utc_now_iso()
    stage = data.get("stage") or "Discovered"
    if stage not in PIPELINE_STAGES:
        stage = "Discovered"

    works = data.get("published_works", [])
    if isinstance(works, str):
        works = [w.strip() for w in works.split(";") if w.strip()]
    sec_genres = data.get("secondary_genres", [])
    if isinstance(sec_genres, str):
        sec_genres = [g.strip() for g in sec_genres.split(",") if g.strip()]

    serial_count = data.get("serial_works_count")
    if serial_count in ("", None):
        serial_count = None
    else:
        try:
            serial_count = int(serial_count)
        except (TypeError, ValueError):
            serial_count = None

    acq_cost = data.get("acquisition_cost")
    if acq_cost in ("", None):
        acq_cost = None
    else:
        try:
            acq_cost = float(acq_cost)
        except (TypeError, ValueError):
            acq_cost = None

    try:
        with get_connection(db_path) as conn:
            cur = conn.execute(
                """
                INSERT INTO authors (
                    author_name, normalized_name, country, language, genre,
                    secondary_genres_json, author_type, bio, published_works_json,
                    serial_works_count, publishing_activity, reader_engagement_signals,
                    community_presence, portfolio_url, normalized_portfolio_url,
                    website_url, normalized_website_domain, contact_url,
                    community_profile_url, profile_identifier, platform_name,
                    public_contact_route, potential_duplicate_flag, duplicate_review_note,
                    discovery_channel, acquisition_source, referral_info, owner,
                    campaign_id, stage, rejection_reason, follow_up_date,
                    last_interaction_at, notes, acquisition_cost, is_sample,
                    created_at, updated_at
                ) VALUES (
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?
                )
                """,
                (
                    author_name,
                    normalize_name(author_name),
                    country,
                    language,
                    (data.get("genre") or "Unknown").strip() or "Unknown",
                    json.dumps(sec_genres),
                    (data.get("author_type") or "Unknown").strip() or "Unknown",
                    (data.get("bio") or "").strip(),
                    json.dumps(works),
                    serial_count,
                    (data.get("publishing_activity") or "Unknown").strip() or "Unknown",
                    (data.get("reader_engagement_signals") or "").strip(),
                    (data.get("community_presence") or "").strip(),
                    portfolio_url,
                    normalize_url_key(portfolio_url),
                    website_url,
                    normalize_domain(website_url or portfolio_url),
                    (data.get("contact_url") or "").strip(),
                    (data.get("community_profile_url") or "").strip(),
                    profile_id,
                    platform_name,
                    (data.get("public_contact_route") or "").strip(),
                    dup_flag,
                    dup_note,
                    (data.get("discovery_channel") or "Manual Entry").strip(),
                    (data.get("acquisition_source") or "").strip(),
                    (data.get("referral_info") or "").strip(),
                    (data.get("owner") or "Unassigned").strip(),
                    data.get("campaign_id"),
                    stage,
                    (data.get("rejection_reason") or "").strip(),
                    (data.get("follow_up_date") or "").strip(),
                    "",
                    (data.get("notes") or "").strip(),
                    acq_cost,
                    1 if is_sample else 0,
                    now,
                    now,
                ),
            )
            author_id = int(cur.lastrowid)
            conn.execute(
                """
                INSERT INTO crm_stage_history (author_id, from_stage, to_stage, reason, actor, changed_at)
                VALUES (?, '', ?, ?, ?, ?)
                """,
                (author_id, stage, f"Added via {data.get('discovery_channel', 'Manual Entry')}", actor, now),
            )
            conn.execute(
                """
                INSERT INTO activity_logs (entity_type, entity_id, action, details, actor, created_at)
                VALUES ('author', ?, 'Author Added', ?, ?, ?)
                """,
                (author_id, f"Added {author_name} ({country})", actor, now),
            )
            conn.commit()
            return author_id
    except sqlite3.IntegrityError:
        return None


def upsert_or_attach_author(
    data: Dict[str, Any],
    source_url: str = "",
    source_type: str = "portfolio",
    source_title: str = "",
    source_fetch_status: str = "search_snippet",
    source_excerpt: str = "",
    actor: str = "Growth Team",
    db_path: Optional[str] = None,
) -> Tuple[int, bool]:
    """
    Create a new author OR attach new source/missing fields to an existing matching author.
    Returns (author_id, was_created).
    """
    existing = find_duplicate_author(
        data.get("author_name", ""),
        portfolio_url=data.get("portfolio_url", ""),
        website_url=data.get("website_url", ""),
        profile_identifier=data.get("profile_identifier", ""),
        platform_name=data.get("platform_name", ""),
        country=data.get("country", ""),
        language=data.get("language", ""),
        db_path=db_path,
    )
    if existing:
        aid = int(existing["id"])
        # Fill missing (Unknown / blank) metadata without overwriting existing verified fields
        updates: Dict[str, Any] = {}
        for field in ("country", "language", "genre", "author_type"):
            cur_val = (existing.get(field) or "").strip()
            new_val = (data.get(field) or "").strip()
            if (not cur_val or cur_val == "Unknown") and new_val and new_val != "Unknown":
                updates[field] = new_val
        for field in ("website_url", "contact_url", "community_profile_url", "profile_identifier", "platform_name"):
            if not (existing.get(field) or "").strip() and (data.get(field) or "").strip():
                updates[field] = data[field].strip()
        if updates:
            update_author_fields(aid, updates, db_path=db_path)
        if source_url:
            add_author_source(
                aid, source_url, source_type=source_type, title=source_title,
                fetch_status=source_fetch_status, extracted_excerpt=source_excerpt,
                platform_name=data.get("platform_name", ""), db_path=db_path,
            )
        return aid, False

    new_id = create_author(data, actor=actor, db_path=db_path)
    if new_id is None:
        # Handle race / IntegrityError by re-fetching matching record
        retry = find_duplicate_author(
            data.get("author_name", ""),
            portfolio_url=data.get("portfolio_url", ""),
            website_url=data.get("website_url", ""),
            profile_identifier=data.get("profile_identifier", ""),
            platform_name=data.get("platform_name", ""),
            country=data.get("country", ""),
            language=data.get("language", ""),
            db_path=db_path,
        )
        if retry:
            aid = int(retry["id"])
            if source_url:
                add_author_source(
                    aid, source_url, source_type=source_type, title=source_title,
                    fetch_status=source_fetch_status, extracted_excerpt=source_excerpt,
                    platform_name=data.get("platform_name", ""), db_path=db_path,
                )
            return aid, False
        raise RuntimeError(f"Failed to insert or resolve author '{data.get('author_name')}'.")

    if source_url:
        add_author_source(
            new_id, source_url, source_type=source_type, title=source_title,
            fetch_status=source_fetch_status, extracted_excerpt=source_excerpt,
            platform_name=data.get("platform_name", ""), db_path=db_path,
        )
    return new_id, True


def _deserialize_author(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    for col, key in [
        ("secondary_genres_json", "secondary_genres"),
        ("published_works_json", "published_works"),
    ]:
        try:
            d[key] = json.loads(d.get(col) or "[]")
        except json.JSONDecodeError:
            d[key] = []
    return d


def get_all_authors(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    """Return all authors joined with latest score, evidence count, and outreach counts."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                a.*,
                s.final_score,
                s.override_score,
                s.priority_category,
                s.override_priority,
                s.evidence_coverage,
                s.is_provisional,
                s.ranking_eligible,
                s.confidence_assessment,
                s.config_version AS score_version,
                s.marked_unsuitable,
                (SELECT COUNT(*) FROM author_sources src WHERE src.author_id = a.id) AS source_count,
                (SELECT COUNT(*) FROM author_evidence ev WHERE ev.author_id = a.id AND ev.evidence_type = 'verified_fact') AS fact_count,
                (SELECT COUNT(*) FROM outreach_drafts od WHERE od.author_id = a.id) AS outreach_draft_count,
                (SELECT COUNT(*) FROM outreach_drafts od WHERE od.author_id = a.id AND od.is_approved = 1) AS outreach_approved_count,
                (SELECT COUNT(*) FROM outreach_drafts od WHERE od.author_id = a.id AND od.is_sent = 1) AS outreach_sent_count
            FROM authors a
            LEFT JOIN author_scores s ON s.author_id = a.id AND s.is_latest = 1
            ORDER BY COALESCE(s.override_score, s.final_score, -1) DESC, a.updated_at DESC, a.id DESC
            """
        ).fetchall()
        return [_deserialize_author(r) for r in rows]


def get_author_by_id(author_id: int, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM authors WHERE id = ?", (author_id,)).fetchone()
        return _deserialize_author(row) if row else None


def update_author_fields(
    author_id: int,
    fields: Dict[str, Any],
    db_path: Optional[str] = None,
) -> None:
    allowed = {
        "author_name", "country", "language", "genre", "secondary_genres",
        "author_type", "bio", "published_works", "serial_works_count",
        "publishing_activity", "reader_engagement_signals", "community_presence",
        "portfolio_url", "website_url", "contact_url", "community_profile_url",
        "profile_identifier", "platform_name", "public_contact_route",
        "potential_duplicate_flag", "duplicate_review_note", "discovery_channel",
        "acquisition_source", "referral_info", "owner", "campaign_id",
        "rejection_reason", "follow_up_date", "last_interaction_at",
        "notes", "acquisition_cost",
    }
    updates: Dict[str, Any] = {}
    for k, v in fields.items():
        if k not in allowed:
            continue
        if k == "secondary_genres":
            updates["secondary_genres_json"] = json.dumps(v if isinstance(v, list) else [])
        elif k == "published_works":
            updates["published_works_json"] = json.dumps(v if isinstance(v, list) else [])
        else:
            updates[k] = v

    if not updates:
        return

    if "author_name" in updates:
        updates["normalized_name"] = normalize_name(str(updates["author_name"]))
    if "portfolio_url" in updates:
        updates["normalized_portfolio_url"] = normalize_url_key(str(updates["portfolio_url"]))
    if "website_url" in updates:
        updates["normalized_website_domain"] = normalize_domain(str(updates["website_url"]))
    updates["updated_at"] = utc_now_iso()

    set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
    values = list(updates.values()) + [author_id]
    with get_connection(db_path) as conn:
        conn.execute(f"UPDATE authors SET {set_clause} WHERE id = ?", values)
        conn.commit()


def update_author_stage(
    author_id: int,
    new_stage: str,
    reason: str = "",
    actor: str = "Growth Team",
    rejection_reason: str = "",
    changed_at: Optional[str] = None,
    db_path: Optional[str] = None,
) -> None:
    """Move an author to a new CRM stage and record timestamped history."""
    if new_stage not in PIPELINE_STAGES:
        raise ValueError(f"Invalid CRM stage: {new_stage}")
    now = changed_at or utc_now_iso()
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT stage, author_name FROM authors WHERE id = ?", (author_id,)).fetchone()
        if not row:
            return
        old_stage = row["stage"]
        if rejection_reason:
            conn.execute(
                "UPDATE authors SET stage = ?, rejection_reason = ?, last_interaction_at = ?, updated_at = ? WHERE id = ?",
                (new_stage, rejection_reason.strip(), now, now, author_id),
            )
        else:
            conn.execute(
                "UPDATE authors SET stage = ?, last_interaction_at = ?, updated_at = ? WHERE id = ?",
                (new_stage, now, now, author_id),
            )
        conn.execute(
            """
            INSERT INTO crm_stage_history (author_id, from_stage, to_stage, reason, actor, changed_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (author_id, old_stage, new_stage, reason.strip(), actor, now),
        )
        conn.execute(
            """
            INSERT INTO activity_logs (entity_type, entity_id, action, details, actor, created_at)
            VALUES ('author', ?, 'Stage Changed', ?, ?, ?)
            """,
            (author_id, f"{row['author_name']}: {old_stage} → {new_stage}. {reason}".strip(), actor, now),
        )
        conn.commit()


def get_stage_history(author_id: Optional[int] = None, db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        if author_id is not None:
            rows = conn.execute(
                """
                SELECT h.*, a.author_name, a.country, a.genre, a.language
                FROM crm_stage_history h
                JOIN authors a ON a.id = h.author_id
                WHERE h.author_id = ?
                ORDER BY h.changed_at ASC, h.id ASC
                """,
                (author_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT h.*, a.author_name, a.country, a.genre, a.language
                FROM crm_stage_history h
                JOIN authors a ON a.id = h.author_id
                ORDER BY h.changed_at DESC, h.id DESC
                """
            ).fetchall()
        return [dict(r) for r in rows]


def delete_author(author_id: int, db_path: Optional[str] = None) -> None:
    with get_connection(db_path) as conn:
        conn.execute("DELETE FROM authors WHERE id = ?", (author_id,))
        conn.commit()


# ---------------------------------------------------------------------------
# Sources & Evidence
# ---------------------------------------------------------------------------

def add_author_source(
    author_id: int,
    source_url: str,
    source_type: str = "portfolio",
    title: str = "",
    fetch_status: str = "not_attempted",
    extracted_excerpt: str = "",
    platform_name: str = "",
    db_path: Optional[str] = None,
) -> int:
    norm_src = normalize_url_key(source_url)
    domain = normalize_domain(source_url)
    platform = extract_platform_name(source_url, platform_name)
    with get_connection(db_path) as conn:
        if norm_src:
            existing = conn.execute(
                "SELECT id FROM author_sources WHERE author_id = ? AND normalized_source_url = ? LIMIT 1",
                (author_id, norm_src),
            ).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE author_sources
                    SET title = COALESCE(NULLIF(?, ''), title),
                        fetch_status = ?,
                        extracted_excerpt = COALESCE(NULLIF(?, ''), extracted_excerpt),
                        fetched_at = ?
                    WHERE id = ?
                    """,
                    (title.strip(), fetch_status, extracted_excerpt, utc_now_iso(), existing["id"]),
                )
                conn.commit()
                return int(existing["id"])

        cur = conn.execute(
            """
            INSERT INTO author_sources (
                author_id, source_url, normalized_source_url, website_domain,
                platform_name, source_type, title, fetch_status, extracted_excerpt, fetched_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                author_id,
                source_url.strip(),
                norm_src,
                domain,
                platform,
                source_type,
                title.strip(),
                fetch_status,
                extracted_excerpt,
                utc_now_iso(),
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def get_author_sources(author_id: int, db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM author_sources WHERE author_id = ? ORDER BY fetched_at DESC, id DESC",
            (author_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def replace_author_evidence(
    author_id: int,
    evidence_items: List[Dict[str, Any]],
    db_path: Optional[str] = None,
) -> None:
    """Replace evidence records for an author atomically."""
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute("DELETE FROM author_evidence WHERE author_id = ?", (author_id,))
        for item in evidence_items:
            conn.execute(
                """
                INSERT INTO author_evidence (
                    author_id, evidence_type, criterion_key, claim_text,
                    source_url, confidence, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    author_id,
                    item.get("evidence_type", "verified_fact"),
                    item.get("criterion_key", ""),
                    (item.get("claim_text") or "").strip(),
                    (item.get("source_url") or "").strip(),
                    item.get("confidence", "medium"),
                    now,
                ),
            )
        conn.commit()


def get_author_evidence(author_id: int, db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM author_evidence WHERE author_id = ? ORDER BY evidence_type, id",
            (author_id,),
        ).fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Author Scores (versioned history)
# ---------------------------------------------------------------------------

def save_author_score(
    author_id: int,
    score_record: Dict[str, Any],
    db_path: Optional[str] = None,
) -> int:
    """Save a new score version for an author, marking previous rows non-latest."""
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute("UPDATE author_scores SET is_latest = 0 WHERE author_id = ?", (author_id,))
        cur = conn.execute(
            """
            INSERT INTO author_scores (
                author_id, config_id, config_version, weights_json,
                criterion_scores_json, criterion_reasons_json, criterion_sources_json,
                missing_info_json, final_score, evidence_coverage, is_provisional,
                ranking_eligible, confidence_assessment, priority_category,
                override_score, override_priority, override_reason, overridden_by,
                marked_unsuitable, recommended_next_action, model_used, is_latest, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                author_id,
                score_record.get("config_id"),
                score_record.get("config_version", "v1"),
                json.dumps(score_record.get("weights", {})),
                json.dumps(score_record.get("criterion_scores", {})),
                json.dumps(score_record.get("criterion_reasons", {})),
                json.dumps(score_record.get("criterion_sources", {})),
                json.dumps(score_record.get("missing_info", [])),
                score_record.get("final_score"),
                float(score_record.get("evidence_coverage", 0.0)),
                1 if score_record.get("is_provisional") else 0,
                1 if score_record.get("ranking_eligible") else 0,
                score_record.get("confidence_assessment", "Unknown"),
                score_record.get("priority_category", "Pending Review"),
                score_record.get("override_score"),
                score_record.get("override_priority", ""),
                score_record.get("override_reason", ""),
                score_record.get("overridden_by", ""),
                1 if score_record.get("marked_unsuitable") else 0,
                score_record.get("recommended_next_action", ""),
                score_record.get("model_used", "python-rubric"),
                now,
            ),
        )
        score_id = int(cur.lastrowid)
        conn.commit()
        return score_id


def _deserialize_score(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    for col, key, default in [
        ("weights_json", "weights", {}),
        ("criterion_scores_json", "criterion_scores", {}),
        ("criterion_reasons_json", "criterion_reasons", {}),
        ("criterion_sources_json", "criterion_sources", {}),
        ("missing_info_json", "missing_info", []),
    ]:
        try:
            d[key] = json.loads(d.get(col) or json.dumps(default))
        except json.JSONDecodeError:
            d[key] = default
    return d


def get_latest_author_score(author_id: int, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM author_scores WHERE author_id = ? AND is_latest = 1 ORDER BY id DESC LIMIT 1",
            (author_id,),
        ).fetchone()
        return _deserialize_score(row) if row else None


def get_author_score_history(author_id: int, db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM author_scores WHERE author_id = ? ORDER BY created_at DESC, id DESC",
            (author_id,),
        ).fetchall()
        return [_deserialize_score(r) for r in rows]


def apply_human_score_override(
    author_id: int,
    override_score: Optional[float],
    override_priority: str,
    reason: str,
    overridden_by: str = "Human Reviewer",
    marked_unsuitable: bool = False,
    db_path: Optional[str] = None,
) -> Optional[int]:
    """Create a new score history record reflecting a mandatory-reason human override."""
    if not (reason or "").strip():
        raise ValueError("A reason is mandatory for score overrides or suitability marks.")

    latest = get_latest_author_score(author_id, db_path=db_path)
    if not latest:
        return None

    new_record = dict(latest)
    new_record["override_score"] = override_score
    new_record["override_priority"] = override_priority
    new_record["override_reason"] = reason.strip()
    new_record["overridden_by"] = overridden_by
    new_record["marked_unsuitable"] = marked_unsuitable
    if marked_unsuitable:
        new_record["override_priority"] = "Unsuitable"
    new_id = save_author_score(author_id, new_record, db_path=db_path)
    log_activity(
        "scoring",
        "Human Score Override",
        f"Override={override_score}, Priority={new_record['override_priority']}, Unsuitable={marked_unsuitable}. Reason: {reason.strip()}",
        entity_id=author_id,
        actor=overridden_by,
        db_path=db_path,
    )
    return new_id


# ---------------------------------------------------------------------------
# Outreach Drafts & Communication Events
# ---------------------------------------------------------------------------

def save_outreach_draft(
    author_id: int,
    channel: str,
    language: str,
    subject: str,
    body: str,
    facts_used: Optional[List[str]] = None,
    personalization_note: str = "",
    insufficient_evidence: bool = False,
    model_used: str = "",
    db_path: Optional[str] = None,
) -> int:
    """Save a new outreach draft. Never marks it as approved or sent automatically."""
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        existing = conn.execute(
            "SELECT id FROM outreach_drafts WHERE author_id = ? AND channel = ? ORDER BY id DESC LIMIT 1",
            (author_id, channel),
        ).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE outreach_drafts SET
                    language = ?, subject = ?, body = ?, facts_used_json = ?,
                    personalization_note = ?, insufficient_evidence = ?,
                    status = 'Draft', is_approved = 0, is_sent = 0,
                    approved_by = '', approved_at = '', sent_at = '',
                    model_used = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    language, subject, body, json.dumps(facts_used or []),
                    personalization_note, 1 if insufficient_evidence else 0,
                    model_used, now, existing["id"],
                ),
            )
            draft_id = int(existing["id"])
        else:
            cur = conn.execute(
                """
                INSERT INTO outreach_drafts (
                    author_id, channel, language, subject, body, facts_used_json,
                    personalization_note, insufficient_evidence, status,
                    is_approved, is_sent, model_used, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Draft', 0, 0, ?, ?, ?)
                """,
                (
                    author_id, channel, language, subject, body,
                    json.dumps(facts_used or []), personalization_note,
                    1 if insufficient_evidence else 0, model_used, now, now,
                ),
            )
            draft_id = int(cur.lastrowid)
        conn.commit()
    log_activity("outreach", "Draft Saved", f"Saved {channel} draft ({language}).", entity_id=author_id, db_path=db_path)
    return draft_id


def get_outreach_drafts(author_id: Optional[int] = None, db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        if author_id is not None:
            rows = conn.execute(
                "SELECT * FROM outreach_drafts WHERE author_id = ? ORDER BY updated_at DESC, id DESC",
                (author_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT od.*, a.author_name, a.country, a.language AS author_language
                FROM outreach_drafts od
                JOIN authors a ON a.id = od.author_id
                ORDER BY od.updated_at DESC, od.id DESC
                """
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["facts_used"] = json.loads(d.get("facts_used_json") or "[]")
            except json.JSONDecodeError:
                d["facts_used"] = []
            out.append(d)
        return out


def approve_outreach_draft(draft_id: int, approved_by: str = "Human Reviewer", db_path: Optional[str] = None) -> None:
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT author_id, channel FROM outreach_drafts WHERE id = ?", (draft_id,)).fetchone()
        if not row:
            return
        conn.execute(
            """
            UPDATE outreach_drafts
            SET status = 'Approved', is_approved = 1, approved_by = ?, approved_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (approved_by, now, now, draft_id),
        )
        conn.commit()
    log_activity(
        "outreach", "Draft Approved", f"Approved {row['channel']} draft.", entity_id=row["author_id"], actor=approved_by, db_path=db_path
    )


def mark_outreach_draft_sent(draft_id: int, actor: str = "Human Reviewer", db_path: Optional[str] = None) -> None:
    """Explicitly mark a human-approved draft as sent and log communication event."""
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT author_id, channel, is_approved FROM outreach_drafts WHERE id = ?", (draft_id,)).fetchone()
        if not row:
            return
        if not row["is_approved"]:
            raise ValueError("Outreach draft must be explicitly approved by a human before marking as sent.")
        conn.execute(
            """
            UPDATE outreach_drafts
            SET status = 'Sent', is_sent = 1, sent_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (now, now, draft_id),
        )
        conn.execute(
            """
            INSERT INTO communication_events (author_id, channel, direction, summary, details, actor, event_at)
            VALUES (?, ?, 'outbound', ?, 'Confirmed human-approved outreach marked as sent.', ?, ?)
            """,
            (row["author_id"], row["channel"], f"Sent {row['channel']}", actor, now),
        )
        conn.commit()
    author = get_author_by_id(row["author_id"], db_path=db_path)
    if author and author["stage"] in ("Discovered", "Researched", "Qualified", "Outreach Drafted"):
        update_author_stage(
            row["author_id"],
            "Outreach Sent",
            reason=f"Confirmed human-approved {row['channel']} send.",
            actor=actor,
            db_path=db_path,
        )


def add_communication_event(
    author_id: int,
    channel: str,
    direction: str,
    summary: str,
    details: str = "",
    actor: str = "Growth Team",
    db_path: Optional[str] = None,
) -> int:
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO communication_events (author_id, channel, direction, summary, details, actor, event_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (author_id, channel, direction, summary.strip(), details.strip(), actor, now),
        )
        conn.execute("UPDATE authors SET last_interaction_at = ?, updated_at = ? WHERE id = ?", (now, now, author_id))
        conn.commit()
        return int(cur.lastrowid)


def get_communication_events(author_id: int, db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM communication_events WHERE author_id = ? ORDER BY event_at DESC, id DESC",
            (author_id,),
        ).fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Follow-up Tasks
# ---------------------------------------------------------------------------

def create_follow_up_task(
    author_id: int,
    task_title: str,
    due_date: str = "",
    assigned_to: str = "Unassigned",
    notes: str = "",
    db_path: Optional[str] = None,
) -> int:
    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO follow_up_tasks (author_id, task_title, due_date, assigned_to, status, notes, created_at)
            VALUES (?, ?, ?, ?, 'Open', ?, ?)
            """,
            (author_id, task_title.strip(), due_date.strip(), assigned_to.strip(), notes.strip(), utc_now_iso()),
        )
        conn.commit()
        return int(cur.lastrowid)


def get_follow_up_tasks(author_id: Optional[int] = None, db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        if author_id is not None:
            rows = conn.execute(
                "SELECT * FROM follow_up_tasks WHERE author_id = ? ORDER BY status, due_date, id DESC",
                (author_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT t.*, a.author_name, a.stage
                FROM follow_up_tasks t
                JOIN authors a ON a.id = t.author_id
                ORDER BY t.status, t.due_date, t.id DESC
                """
            ).fetchall()
        return [dict(r) for r in rows]


def update_follow_up_task_status(task_id: int, status: str, db_path: Optional[str] = None) -> None:
    completed = utc_now_iso() if status == "Done" else ""
    with get_connection(db_path) as conn:
        conn.execute(
            "UPDATE follow_up_tasks SET status = ?, completed_at = ? WHERE id = ?",
            (status, completed, task_id),
        )
        conn.commit()


# ---------------------------------------------------------------------------
# Onboarding Automation Rules & Logs
# ---------------------------------------------------------------------------

def save_automation_rule(data: Dict[str, Any], db_path: Optional[str] = None) -> int:
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        if data.get("id"):
            conn.execute(
                """
                UPDATE automation_rules SET
                    name = ?, trigger_condition = ?, delay_hours = ?,
                    reminder_type = ?, reminder_message = ?, responsible_member = ?,
                    escalation_condition = ?, is_enabled = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    data["name"].strip(), data["trigger_condition"], int(data.get("delay_hours", 48)),
                    data.get("reminder_type", "In-App Reminder"), data["reminder_message"].strip(),
                    data.get("responsible_member", "Onboarding Lead"), data.get("escalation_condition", ""),
                    1 if data.get("is_enabled", True) else 0, now, int(data["id"]),
                ),
            )
            conn.commit()
            return int(data["id"])
        cur = conn.execute(
            """
            INSERT INTO automation_rules (
                name, trigger_condition, delay_hours, reminder_type,
                reminder_message, responsible_member, escalation_condition,
                is_enabled, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["name"].strip(), data["trigger_condition"], int(data.get("delay_hours", 48)),
                data.get("reminder_type", "In-App Reminder"), data["reminder_message"].strip(),
                data.get("responsible_member", "Onboarding Lead"), data.get("escalation_condition", ""),
                1 if data.get("is_enabled", True) else 0, now, now,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def get_automation_rules(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT * FROM automation_rules ORDER BY id ASC").fetchall()
        return [dict(r) for r in rows]


def log_automation_execution(
    rule_id: Optional[int],
    author_id: Optional[int],
    rule_name: str,
    trigger_condition: str,
    message_preview: str,
    status: str = "Executed",
    execution_mode: str = "Simulated",
    db_path: Optional[str] = None,
) -> int:
    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO automation_execution_logs (
                rule_id, author_id, rule_name, trigger_condition,
                execution_mode, status, message_preview, executed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (rule_id, author_id, rule_name, trigger_condition, execution_mode, status, message_preview, utc_now_iso()),
        )
        conn.commit()
        return int(cur.lastrowid)


def get_automation_execution_logs(limit: int = 100, db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT l.*, a.author_name
            FROM automation_execution_logs l
            LEFT JOIN authors a ON a.id = l.author_id
            ORDER BY l.executed_at DESC, l.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Community Messages
# ---------------------------------------------------------------------------

def add_community_message(data: Dict[str, Any], is_sample: bool = False, db_path: Optional[str] = None) -> int:
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO community_messages (
                source_platform, sender_handle, channel_name, message_text,
                category, suggested_response, source_docs_json, confidence,
                needs_escalation, status, approved_response, is_sample,
                received_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data.get("source_platform", "Discord (Import)"),
                data["sender_handle"].strip(),
                data.get("channel_name", "#new-authors"),
                data["message_text"].strip(),
                data.get("category", "Unclassified"),
                data.get("suggested_response", ""),
                json.dumps(data.get("source_docs", [])),
                data.get("confidence", "low"),
                1 if data.get("needs_escalation") else 0,
                data.get("status", "New"),
                data.get("approved_response", ""),
                1 if is_sample else 0,
                data.get("received_at") or now,
                now,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def get_community_messages(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT * FROM community_messages ORDER BY received_at DESC, id DESC").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["source_docs"] = json.loads(d.get("source_docs_json") or "[]")
            except json.JSONDecodeError:
                d["source_docs"] = []
            out.append(d)
        return out


def update_community_message(msg_id: int, updates: Dict[str, Any], db_path: Optional[str] = None) -> None:
    allowed = {
        "category", "suggested_response", "confidence", "needs_escalation",
        "status", "approved_response",
    }
    cols = {k: v for k, v in updates.items() if k in allowed}
    if "source_docs" in updates:
        cols["source_docs_json"] = json.dumps(updates["source_docs"])
    if not cols:
        return
    cols["updated_at"] = utc_now_iso()
    set_clause = ", ".join(f"{k} = ?" for k in cols.keys())
    with get_connection(db_path) as conn:
        conn.execute(f"UPDATE community_messages SET {set_clause} WHERE id = ?", list(cols.values()) + [msg_id])
        conn.commit()


def reset_database(db_path: Optional[str] = None) -> None:
    """Clear all data and re-initialize default scoring config."""
    with get_connection(db_path) as conn:
        for table in [
            "activity_logs", "community_messages", "automation_execution_logs",
            "automation_rules", "follow_up_tasks", "crm_stage_history",
            "communication_events", "outreach_drafts", "author_scores",
            "author_evidence", "author_sources", "authors",
            "scoring_configurations", "campaigns",
        ]:
            conn.execute(f"DELETE FROM {table};")
        conn.commit()
    init_db(db_path=db_path)
