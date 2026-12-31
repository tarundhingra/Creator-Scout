"""Automated test suite for Live CreatorScout (Gemini 3.5 Flash Lite)."""

import sys
from pathlib import Path

import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.settings import DEFAULT_SCORING_WEIGHTS, GEMINI_MODEL, get_gemini_model  # noqa: E402
from database.db import (  # noqa: E402
    apply_human_score_override,
    approve_outreach_draft,
    create_author,
    create_scoring_config_version,
    find_duplicate_author,
    get_active_scoring_config,
    get_all_authors,
    get_author_by_id,
    get_author_score_history,
    get_author_sources,
    get_latest_author_score,
    get_outreach_drafts,
    get_stage_history,
    init_db,
    mark_outreach_draft_sent,
    normalize_url_key,
    save_author_score,
    save_outreach_draft,
    update_author_stage,
    upsert_or_attach_author,
)
from modules.overview import compute_funnel_metrics  # noqa: E402
from services.gemini_service import (  # noqa: E402
    AuthorResearchOutput,
    GeminiServiceError,
    generate_structured_json,
)
from services.scoring_engine import (  # noqa: E402
    calculate_author_score,
    validate_weights,
)
from services.search_service import search_public_authors  # noqa: E402
from utils.helpers import standardize_authors_dataframe  # noqa: E402


@pytest.fixture
def temp_db(tmp_path):
    db_file = str(tmp_path / "test_live_creator_scout.db")
    init_db(db_path=db_file)
    return db_file


def test_gemini_model_is_strictly_locked():
    assert GEMINI_MODEL == "gemini-3.5-flash-lite"
    assert get_gemini_model() == "gemini-3.5-flash-lite"


def test_missing_gemini_key_raises_error_without_mock(monkeypatch):
    monkeypatch.setattr("services.gemini_service.get_gemini_api_key", lambda: "")
    with pytest.raises(GeminiServiceError, match="GEMINI_API_KEY"):
        generate_structured_json("Test prompt", AuthorResearchOutput)


def test_missing_tavily_key_returns_clear_error(monkeypatch):
    monkeypatch.setattr("services.search_service.get_tavily_api_key", lambda: "")
    res = search_public_authors("German fantasy authors")
    assert res["ok"] is False
    assert res["results"] == []
    assert "TAVILY_API_KEY" in res["message"]


def test_invalid_json_from_gemini_raises_clean_error(monkeypatch):
    class FakeResp:
        parsed = None
        text = "{not-valid-json"

    class FakeModels:
        def generate_content(self, **kwargs):
            assert kwargs["model"] == "gemini-3.5-flash-lite"
            return FakeResp()

    class FakeClient:
        models = FakeModels()

    monkeypatch.setattr("services.gemini_service.get_gemini_api_key", lambda: "fake-test-key")
    monkeypatch.setattr("services.gemini_service._build_client", lambda key: FakeClient())
    with pytest.raises(GeminiServiceError):
        generate_structured_json("Test", AuthorResearchOutput, max_retries=1)


def test_empty_database_starts_clean(temp_db):
    authors = get_all_authors(db_path=temp_db)
    assert authors == []
    metrics = compute_funnel_metrics(authors)
    assert metrics["discovered"] == 0
    assert metrics["outreach_sent"] == 0
    assert metrics["avg_score"] is None


def test_weight_validation():
    ok, _ = validate_weights(DEFAULT_SCORING_WEIGHTS)
    assert ok is True
    bad = dict(DEFAULT_SCORING_WEIGHTS, contactability=20.0)
    ok_bad, msg = validate_weights(bad)
    assert ok_bad is False
    assert "100%" in msg


def test_weighted_scoring_and_missing_evidence_handling():
    full = {
        "serial_storytelling_experience": 90,
        "genre_content_fit": 85,
        "language_market_fit": 90,
        "audience_community_engagement": 80,
        "contactability": 70,
    }
    res = calculate_author_score(full, DEFAULT_SCORING_WEIGHTS)
    assert res["evidence_coverage"] == 100.0
    assert res["is_provisional"] is False
    assert res["priority_category"] == "High Priority"
    assert res["final_score"] == pytest.approx(85.2, abs=0.1)

    partial = dict(full, audience_community_engagement=None, contactability=None)
    p_res = calculate_author_score(partial, DEFAULT_SCORING_WEIGHTS)
    assert p_res["evidence_coverage"] == 75.0
    assert p_res["is_provisional"] is True
    assert p_res["criterion_scores"]["contactability"] is None


def test_csv_validation_and_duplicate_detection(temp_db):
    bad = pd.DataFrame({"Author Name": ["Test"], "Country": ["Germany"]})
    _, errs = standardize_authors_dataframe(bad)
    assert len(errs) == 1

    a1 = create_author(
        {
            "author_name": "Real Author Entry",
            "country": "Germany",
            "language": "German",
            "genre": "Fantasy",
            "portfolio_url": "https://example.org/authors/real-author/",
        },
        db_path=temp_db,
    )
    assert a1 is not None
    assert create_author(
        {"author_name": "Real Author Entry", "portfolio_url": "http://www.example.org/authors/real-author"},
        db_path=temp_db,
    ) is None
    assert find_duplicate_author("Real Author Entry", portfolio_url="http://www.example.org/authors/real-author", db_path=temp_db) is not None


def test_dedupe_9_multiple_authors_same_list_page_url(temp_db):
    """Multiple distinct French authors extracted from the exact same directory/list URL must all be stored separately."""
    shared_url = "https://directory.example.fr/french-romance-authors"
    names = ["Camille Laurent", "Julien Moreau", "Amélie Girard"]
    ids = []
    for name in names:
        aid, created = upsert_or_attach_author(
            {
                "author_name": name,
                "country": "France",
                "language": "French",
                "genre": "Romance",
                "portfolio_url": shared_url,
                "platform_name": "directory.example.fr",
            },
            source_url=shared_url,
            source_type="tavily_search",
            db_path=temp_db,
        )
        assert created is True
        ids.append(aid)
    assert len(set(ids)) == 3
    assert len(get_all_authors(db_path=temp_db)) == 3

    # Re-saving the exact same author from the same list URL with tracking params MUST dedupe
    dup_id, created_dup = upsert_or_attach_author(
        {
            "author_name": "Camille Laurent",
            "country": "France",
            "language": "French",
            "genre": "Romance",
            "portfolio_url": shared_url + "/?utm_source=google",
            "platform_name": "directory.example.fr",
        },
        source_url=shared_url + "/?utm_source=google",
        db_path=temp_db,
    )
    assert created_dup is False
    assert dup_id == ids[0]


def test_dedupe_1_different_authors_same_domain(temp_db):
    a1 = create_author({"author_name": "John Smith", "portfolio_url": "https://example.com/authors/john", "website_url": "https://example.com"}, db_path=temp_db)
    a2 = create_author({"author_name": "Jane Doe", "portfolio_url": "https://example.com/authors/jane", "website_url": "https://example.com"}, db_path=temp_db)
    assert a1 is not None and a2 is not None and a1 != a2
    assert len(get_all_authors(db_path=temp_db)) == 2


def test_dedupe_2_different_authors_same_platform(temp_db):
    a1 = create_author({"author_name": "Author A", "platform_name": "wattpad", "profile_identifier": "u1001"}, db_path=temp_db)
    a2 = create_author({"author_name": "Author B", "platform_name": "wattpad", "profile_identifier": "u1002"}, db_path=temp_db)
    assert a1 is not None and a2 is not None and a1 != a2
    # Same platform + same profile ID MUST dedupe
    assert create_author({"author_name": "Author A Clone", "platform_name": "wattpad", "profile_identifier": "U1001"}, db_path=temp_db) is None


def test_dedupe_3_same_author_tracking_params(temp_db):
    assert normalize_url_key("https://www.example.com/authors/john?utm_source=google&utm_medium=cpc#bio") == normalize_url_key("https://example.com/authors/john")
    a1, created1 = upsert_or_attach_author({"author_name": "John", "portfolio_url": "https://example.com/authors/john?utm_source=google"}, db_path=temp_db)
    a2, created2 = upsert_or_attach_author({"author_name": "John", "portfolio_url": "https://example.com/authors/john"}, db_path=temp_db)
    assert created1 is True
    assert created2 is False
    assert a1 == a2


def test_dedupe_4_same_author_trailing_slash(temp_db):
    a1, c1 = upsert_or_attach_author({"author_name": "John", "portfolio_url": "https://example.com/authors/john/"}, db_path=temp_db)
    a2, c2 = upsert_or_attach_author({"author_name": "John", "portfolio_url": "https://example.com/authors/john"}, db_path=temp_db)
    assert c1 is True and c2 is False and a1 == a2


def test_dedupe_5_same_author_multiple_sources(temp_db):
    a1, c1 = upsert_or_attach_author(
        {"author_name": "Clara", "portfolio_url": "https://example.com/authors/clara"},
        source_url="https://example.com/authors/clara",
        source_type="tavily_search",
        db_path=temp_db,
    )
    a2, c2 = upsert_or_attach_author(
        {"author_name": "Clara", "portfolio_url": "https://example.com/authors/clara/"},
        source_url="https://press.example.org/interviews/clara",
        source_type="interview",
        db_path=temp_db,
    )
    assert c1 is True and c2 is False and a1 == a2
    sources = get_author_sources(a1, db_path=temp_db)
    assert len(sources) == 2


def test_dedupe_6_similar_names_different_profiles(temp_db):
    a1 = create_author({"author_name": "John Smith", "portfolio_url": "https://example.com/authors/john-smith"}, db_path=temp_db)
    a2 = create_author({"author_name": "John Smith", "portfolio_url": "https://anotherplatform.com/creator/john-smith"}, db_path=temp_db)
    assert a1 is not None and a2 is not None and a1 != a2
    # Must NOT auto-merge; second record flagged for manual review
    assert get_author_by_id(a2, db_path=temp_db)["potential_duplicate_flag"] == 1


def test_dedupe_7_different_authors_same_website_and_genre(temp_db):
    a1 = create_author(
        {"author_name": "Anna", "website_url": "https://serialhub.example", "portfolio_url": "https://serialhub.example/anna", "country": "Germany", "language": "German", "genre": "Fantasy"},
        db_path=temp_db,
    )
    a2 = create_author(
        {"author_name": "Lukas", "website_url": "https://serialhub.example", "portfolio_url": "https://serialhub.example/lukas", "country": "Germany", "language": "German", "genre": "Fantasy"},
        db_path=temp_db,
    )
    assert a1 is not None and a2 is not None and a1 != a2


def test_dedupe_8_bulk_discovery_10_authors_same_website(temp_db):
    ids = set()
    for i in range(1, 11):
        aid, created = upsert_or_attach_author(
            {
                "author_name": f"Author {i}",
                "website_url": "https://platform.example",
                "portfolio_url": f"https://platform.example/authors/author-{i}",
                "platform_name": "platform.example",
                "country": "Germany",
                "language": "German",
                "genre": "Fantasy",
            },
            source_url=f"https://platform.example/authors/author-{i}",
            db_path=temp_db,
        )
        assert created is True
        ids.add(aid)
    assert len(ids) == 10
    assert len(get_all_authors(db_path=temp_db)) == 10


def test_outreach_approval_and_scoring_versioning(temp_db):
    aid = create_author({"author_name": "Draft Test", "country": "France", "language": "French", "genre": "Romance"}, db_path=temp_db)
    draft_id = save_outreach_draft(aid, "initial_email", "French", "Bonjour", "Body", model_used=GEMINI_MODEL, db_path=temp_db)
    assert get_outreach_drafts(author_id=aid, db_path=temp_db)[0]["is_sent"] == 0
    with pytest.raises(ValueError, match="approved"):
        mark_outreach_draft_sent(draft_id, db_path=temp_db)
    approve_outreach_draft(draft_id, approved_by="Reviewer", db_path=temp_db)
    mark_outreach_draft_sent(draft_id, actor="Reviewer", db_path=temp_db)
    assert get_outreach_drafts(author_id=aid, db_path=temp_db)[0]["is_sent"] == 1

    cfg1 = get_active_scoring_config(db_path=temp_db)
    save_author_score(aid, {
        "config_id": cfg1["id"],
        "config_version": cfg1["version_name"],
        "weights": cfg1["weights"],
        "criterion_scores": {"serial_storytelling_experience": 80, "genre_content_fit": 80, "language_market_fit": 80, "audience_community_engagement": 80, "contactability": 80},
        "final_score": 80.0,
        "evidence_coverage": 100.0,
        "is_provisional": False,
        "ranking_eligible": True,
        "priority_category": "High Priority",
        "model_used": GEMINI_MODEL,
    }, db_path=temp_db)
    with pytest.raises(ValueError, match="reason"):
        apply_human_score_override(aid, 90.0, "High Priority", "", db_path=temp_db)
    apply_human_score_override(aid, 90.0, "High Priority", "Manual review", db_path=temp_db)
    assert get_latest_author_score(aid, db_path=temp_db)["override_score"] == 90.0
    assert len(get_author_score_history(aid, db_path=temp_db)) == 2
    create_scoring_config_version(
        {"serial_storytelling_experience": 40, "genre_content_fit": 20, "language_market_fit": 20, "audience_community_engagement": 10, "contactability": 10},
        version_name="v2", db_path=temp_db,
    )
    assert get_active_scoring_config(db_path=temp_db)["version_number"] == 2
    update_author_stage(aid, "Interested", reason="Confirmed reply", db_path=temp_db)
    assert len(get_stage_history(author_id=aid, db_path=temp_db)) >= 2
