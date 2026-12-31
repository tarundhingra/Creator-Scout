"""Prompt builders for all Gemini 3.5 Flash Lite operations in CreatorScout."""

import json
from typing import Any, Dict, List


def build_discovery_extraction_prompt(
    search_results: List[Dict[str, str]],
    target_country: str,
    target_language: str,
    target_genre: str,
) -> str:
    return f"""Analyze these real Tavily web search results and extract ONLY genuine fiction author candidates explicitly mentioned in the results.

STRICT RULES:
- Never invent authors, titles, nationalities, or URLs.
- Only include URLs copied verbatim from the search results below.
- Never infer country or writing language from an author's name — use 'Unknown' if not explicitly supported.
- If a result is just a generic listicle without a specific identifiable author, omit it or note it in `notes`.

TARGET CONTEXT:
- Country: {target_country}
- Language: {target_language}
- Genre: {target_genre}

SEARCH RESULTS:
{json.dumps(search_results, ensure_ascii=False, indent=2)}
"""


def build_research_prompt(author: Dict[str, Any], web_extract: Dict[str, str]) -> str:
    return f"""You are a meticulous international fiction author researcher for CreatorScout.
Extract ONLY facts explicitly supported by the author record or fetched public web content.

STRICT DATA INTEGRITY RULES:
- Never invent published works, audience size, engagement stats, emails, or nationalities.
- Never infer country, nationality, gender, or writing language from an author's name.
- Use 'Unknown' or null whenever evidence is missing.
- Clearly separate:
  1. verified_facts (directly supported by retrieved sources)
  2. ai_hypotheses (reasonable assessments requiring human verification, including Pocket FM UGC audio-fiction fit)
  3. missing_information (details that could not be verified)

AUTHOR RECORD:
{json.dumps({
    "author_name": author.get("author_name"),
    "country": author.get("country"),
    "language": author.get("language"),
    "genre": author.get("genre"),
    "portfolio_url": author.get("portfolio_url"),
    "website_url": author.get("website_url"),
    "contact_url": author.get("contact_url"),
    "community_profile_url": author.get("community_profile_url"),
    "notes": author.get("notes"),
}, ensure_ascii=False, indent=2)}

PUBLIC WEB EXTRACT (status={web_extract.get('status')}):
Source URL: {web_extract.get('source_url')}
Title: {web_extract.get('title')}
Meta Description: {web_extract.get('meta_description')}
Excerpt:
{web_extract.get('text_excerpt', '')[:4500]}
"""


def build_scoring_prompt(
    author: Dict[str, Any],
    verified_facts: List[str],
    target_country: str,
    target_language: str,
    target_genres: List[str],
) -> str:
    return f"""Evaluate this fiction author across 5 criteria (0-100 each) for international serialized audio-fiction UGC acquisition.

CRITICAL RULES:
- DO NOT calculate a final weighted score (Python computes it independently).
- If evidence for a criterion is missing or unverified, return score=null (NOT 0).
- Never infer language or nationality from the author's name.
- Never judge writing quality without public samples.
- Provide concise reasoning, supporting_evidence list, confidence, and source URLs.

TARGET CAMPAIGN:
- Target Country: {target_country or 'Europe / LATAM'}
- Target Language: {target_language or 'German / French / Spanish'}
- Target Genres: {', '.join(target_genres)}

AUTHOR PROFILE:
{json.dumps({
    "author_name": author.get("author_name"),
    "country": author.get("country"),
    "language": author.get("language"),
    "genre": author.get("genre"),
    "secondary_genres": author.get("secondary_genres"),
    "serial_works_count": author.get("serial_works_count"),
    "published_works": author.get("published_works"),
    "publishing_activity": author.get("publishing_activity"),
    "reader_engagement_signals": author.get("reader_engagement_signals"),
    "community_presence": author.get("community_presence"),
    "portfolio_url": author.get("portfolio_url"),
    "website_url": author.get("website_url"),
    "public_contact_route": author.get("public_contact_route"),
    "contact_url": author.get("contact_url"),
}, ensure_ascii=False, indent=2)}

VERIFIED FACTS:
{json.dumps(verified_facts, ensure_ascii=False, indent=2)}
"""


def build_outreach_prompt(
    author: Dict[str, Any],
    channel_label: str,
    outreach_language: str,
    verified_facts: List[str],
) -> str:
    return f"""Write a concise, natural, human-sounding {channel_label} in {outreach_language} inviting this fiction author to explore a serialized audio-fiction UGC opportunity (Pocket FM international UGC vertical context — independent outreach draft).

RULES:
- Use ONLY verified facts below. Never invent achievements, titles, stats, or relationships.
- Avoid generic AI-sounding phrases ("I hope this finds you well", "I stumbled upon", "revolutionary").
- Localize naturally for {outreach_language}.
- If verified facts are sparse, set insufficient_evidence=true and keep personalization modest without fabricating details.
- Never promise unapproved monetary payouts or contract terms.
- List the exact facts used in facts_used.

AUTHOR: {author.get('author_name')}
COUNTRY: {author.get('country')}
LANGUAGE: {author.get('language')}
GENRE: {author.get('genre')}
WORKS: {', '.join(author.get('published_works') or []) or 'Unknown'}

VERIFIED FACTS:
{json.dumps(verified_facts, ensure_ascii=False, indent=2)}
"""


def build_community_prompt(
    message_text: str,
    knowledge_base: List[Dict[str, str]],
    categories: List[str],
) -> str:
    return f"""Classify this imported creator community message and draft a grounded, policy-safe reply.

ALLOWED CATEGORIES:
{json.dumps(categories)}

USER-PROVIDED KNOWLEDGE BASE (use ONLY these facts):
{json.dumps(knowledge_base, ensure_ascii=False, indent=2)}

RULES:
- Never invent payout amounts, contract terms, or platform policies.
- Set needs_escalation=true for complaints, payment/legal disputes, copyright issues, or questions not covered by the provided knowledge base.
- Cite relevant source_doc_ids when used.

COMMUNITY MESSAGE:
{message_text}
"""


def build_onboarding_guidance_prompt(
    author: Dict[str, Any],
    missing_info: List[str],
    follow_up_tasks: List[Dict[str, Any]],
) -> str:
    return f"""Create a practical, personalized author onboarding plan to help move this author toward their first published story.

AUTHOR PROFILE:
{json.dumps({
    "author_name": author.get("author_name"),
    "country": author.get("country"),
    "language": author.get("language"),
    "genre": author.get("genre"),
    "stage": author.get("stage"),
    "notes": author.get("notes"),
}, ensure_ascii=False, indent=2)}

MISSING INFORMATION:
{json.dumps(missing_info, ensure_ascii=False)}

OPEN FOLLOW-UP TASKS:
{json.dumps([t.get("task_title") for t in follow_up_tasks], ensure_ascii=False)}

Do not fabricate platform terms, payout amounts, or registration events.
"""


def build_growth_insights_prompt(metrics_summary: Dict[str, Any]) -> str:
    return f"""Analyze these REAL database growth metrics for CreatorScout and provide concise, actionable growth recommendations.

RULES:
- Base every observation strictly on the numbers provided.
- Never fabricate benchmarks, conversion rates, or missing data.
- Clearly note sample-size or data limitations in `data_limitations`.

METRICS SNAPSHOT:
{json.dumps(metrics_summary, ensure_ascii=False, indent=2)}
"""
