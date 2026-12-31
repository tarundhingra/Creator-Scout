"""Live Tavily Search service for permitted public author discovery.

Never returns fake or cached placeholder search results.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List

import requests

from config.settings import get_tavily_api_key

TAVILY_ENDPOINT = "https://api.tavily.com/search"


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def search_public_authors(
    query: str,
    max_results: int = 8,
    timeout: int = 15,
) -> Dict[str, Any]:
    """
    Execute a live Tavily Search API request for public fiction author pages.
    Returns {'ok': bool, 'results': list[dict], 'message': str, 'retrieved_at': str}.
    """
    api_key = get_tavily_api_key()
    if not api_key:
        return {
            "ok": False,
            "results": [],
            "retrieved_at": "",
            "message": (
                "TAVILY_API_KEY is not configured. Automated author discovery requires a Tavily API key "
                "in `.env`, Streamlit Secrets, or Settings. You can still use manual entry or CSV import."
            ),
        }

    try:
        resp = requests.post(
            TAVILY_ENDPOINT,
            json={
                "api_key": api_key,
                "query": query,
                "search_depth": "basic",
                "max_results": max_results,
                "include_answer": False,
            },
            timeout=timeout,
        )
        if resp.status_code in (401, 403):
            return {
                "ok": False,
                "results": [],
                "retrieved_at": "",
                "message": "Tavily API authentication failed. Verify your `TAVILY_API_KEY`.",
            }
        if resp.status_code == 429:
            return {
                "ok": False,
                "results": [],
                "retrieved_at": "",
                "message": "Tavily API rate limit or quota exceeded (HTTP 429). Please retry later.",
            }
        resp.raise_for_status()
        payload = resp.json()
        results: List[Dict[str, str]] = [
            {
                "title": r.get("title", ""),
                "url": r.get("url", ""),
                "snippet": r.get("content", ""),
            }
            for r in payload.get("results", [])
        ]
        return {
            "ok": True,
            "results": results,
            "retrieved_at": _utc_now(),
            "message": f"Retrieved {len(results)} live public result(s) from Tavily.",
        }
    except requests.Timeout:
        return {
            "ok": False,
            "results": [],
            "retrieved_at": "",
            "message": "Tavily search timed out. Please retry.",
        }
    except requests.RequestException as exc:
        return {
            "ok": False,
            "results": [],
            "retrieved_at": "",
            "message": f"Network error calling Tavily Search ({type(exc).__name__}).",
        }


def test_tavily_connection(api_key_override: str = "") -> Dict[str, str]:
    """Run a lightweight connectivity check against Tavily Search API."""
    api_key = (api_key_override or "").strip().strip('"').strip("'") or get_tavily_api_key()
    if not api_key:
        return {"ok": "false", "message": "TAVILY_API_KEY is not configured."}
    try:
        resp = requests.post(
            TAVILY_ENDPOINT,
            json={"api_key": api_key, "query": "fiction author portfolio", "max_results": 1},
            timeout=10,
        )
        if resp.status_code in (401, 403):
            return {"ok": "false", "message": "Tavily authentication failed (invalid API key)."}
        resp.raise_for_status()
        return {"ok": "true", "message": "Connected to Tavily Search API successfully."}
    except Exception as exc:
        return {"ok": "false", "message": f"Tavily connection failed ({type(exc).__name__})."}
