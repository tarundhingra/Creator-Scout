"""Polite public website content extraction (respects robots.txt and rate limits).

Reuses and hardens GTM Pilot's requests + BeautifulSoup extraction module.
"""

import time
from typing import Dict
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

DEFAULT_TIMEOUT = 8
MAX_TEXT_CHARS = 5000
MIN_REQUEST_INTERVAL_SEC = 1.0
HEADERS = {
    "User-Agent": "CreatorScoutBot/1.0 (Proof-of-Work Research Tool; polite public crawl)",
    "Accept-Language": "en-US,en;q=0.9,de;q=0.8,fr;q=0.8,es;q=0.8",
}

_last_request_by_host: Dict[str, float] = {}


def normalize_url(url: str) -> str:
    """Ensure a URL has an http/https scheme; return empty string if invalid."""
    raw = (url or "").strip()
    if not raw:
        return ""
    if not raw.startswith(("http://", "https://")):
        raw = f"https://{raw}"
    parsed = urlparse(raw)
    if not parsed.netloc or "." not in parsed.netloc:
        return ""
    return raw


def is_allowed_by_robots(url: str, user_agent: str = "CreatorScoutBot") -> bool:
    """Check robots.txt before fetching a public URL. Defaults to True if robots.txt is absent."""
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    rp = RobotFileParser()
    try:
        resp = requests.get(robots_url, headers=HEADERS, timeout=4)
        if resp.status_code == 200:
            rp.parse(resp.text.splitlines())
            return rp.can_fetch(user_agent, url)
        return True
    except requests.RequestException:
        return True


def _apply_rate_limit(host: str) -> None:
    now = time.monotonic()
    last = _last_request_by_host.get(host, 0.0)
    elapsed = now - last
    if elapsed < MIN_REQUEST_INTERVAL_SEC:
        time.sleep(MIN_REQUEST_INTERVAL_SEC - elapsed)
    _last_request_by_host[host] = time.monotonic()


def fetch_public_page(url: str, timeout: int = DEFAULT_TIMEOUT, check_robots: bool = True) -> Dict[str, str]:
    """
    Fetch readable text from a permitted public web page.
    Never attempts to bypass logins, paywalls, or anti-bot restrictions.
    """
    if not (url or "").strip():
        return {
            "status": "not_provided",
            "source_url": "",
            "title": "",
            "meta_description": "",
            "text_excerpt": "",
            "error": "No URL provided.",
        }

    normalized = normalize_url(url)
    if not normalized:
        return {
            "status": "invalid_url",
            "source_url": url.strip(),
            "title": "",
            "meta_description": "",
            "text_excerpt": "",
            "error": "Invalid URL format.",
        }

    if check_robots and not is_allowed_by_robots(normalized):
        return {
            "status": "blocked_robots",
            "source_url": normalized,
            "title": "",
            "meta_description": "",
            "text_excerpt": "",
            "error": "Skipped per robots.txt directive.",
        }

    host = urlparse(normalized).netloc
    _apply_rate_limit(host)

    try:
        resp = requests.get(normalized, headers=HEADERS, timeout=timeout, allow_redirects=True)
        if resp.status_code in (401, 403, 429):
            return {
                "status": "restricted",
                "source_url": normalized,
                "title": "",
                "meta_description": "",
                "text_excerpt": "",
                "error": f"Site returned HTTP {resp.status_code}; respecting access restriction.",
            }
        resp.raise_for_status()
    except requests.Timeout:
        return {
            "status": "unavailable",
            "source_url": normalized,
            "title": "",
            "meta_description": "",
            "text_excerpt": "",
            "error": f"Request timed out after {timeout}s.",
        }
    except requests.RequestException as exc:
        return {
            "status": "unavailable",
            "source_url": normalized,
            "title": "",
            "meta_description": "",
            "text_excerpt": "",
            "error": f"Could not access URL ({type(exc).__name__}).",
        }

    content_type = resp.headers.get("Content-Type", "").lower()
    if "text/html" not in content_type and "application/xhtml" not in content_type:
        return {
            "status": "unavailable",
            "source_url": resp.url or normalized,
            "title": "",
            "meta_description": "",
            "text_excerpt": "",
            "error": f"Non-HTML content type: {content_type or 'unknown'}.",
        }

    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "iframe"]):
        tag.decompose()

    title = soup.title.get_text(strip=True) if soup.title else ""
    meta_desc = ""
    meta_tag = soup.find("meta", attrs={"name": "description"}) or soup.find(
        "meta", attrs={"property": "og:description"}
    )
    if meta_tag and meta_tag.get("content"):
        meta_desc = str(meta_tag["content"]).strip()

    lines = [line.strip() for line in soup.get_text(separator="\n").splitlines()]
    cleaned_lines = [line for line in lines if len(line) > 2]
    excerpt = "\n".join(cleaned_lines)[:MAX_TEXT_CHARS]

    return {
        "status": "success" if (excerpt or title or meta_desc) else "unavailable",
        "source_url": resp.url or normalized,
        "title": title,
        "meta_description": meta_desc,
        "text_excerpt": excerpt,
        "error": "" if (excerpt or title or meta_desc) else "Page returned no readable text.",
    }
