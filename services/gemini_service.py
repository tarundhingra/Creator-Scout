"""Centralized Google Gemini 3.5 Flash Lite service (google-genai SDK).

Every AI-powered operation in CreatorScout MUST go through this module.
- Model is strictly locked to `GEMINI_MODEL` (`gemini-3.5-flash-lite`).
- No silent fallback to any other Gemini model or LLM provider.
- No mock/placeholder responses on missing keys or API failures.
- Secrets are never logged or exposed in error messages.
"""

import json
import logging
import time
from typing import Any, Dict, List, Optional, Type

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from config.settings import GEMINI_MODEL, get_gemini_api_key

logger = logging.getLogger("creatorscout.gemini")

DEFAULT_TIMEOUT_MS = 45000


class GeminiServiceError(Exception):
    """Raised when Gemini 3.5 Flash Lite is unconfigured or an API call fails."""


# --- Structured Output Schemas (Pydantic) ---

class DiscoveredAuthorCandidate(BaseModel):
    author_name: str = Field(description="Author name explicitly shown in the search result, or empty if unclear.")
    country: str = Field(default="Unknown", description="Explicitly supported country/market, else 'Unknown'.")
    language: str = Field(default="Unknown", description="Explicitly supported writing language, else 'Unknown'.")
    genre: str = Field(default="Unknown", description="Explicitly supported fiction genre, else 'Unknown'.")
    author_type: str = Field(default="Unknown", description="Observed author category or 'Unknown'.")
    publishing_platforms: List[str] = Field(default_factory=list, description="Explicitly mentioned platforms.")
    source_url: str = Field(default="", description="Exact URL from the provided search results.")
    evidence_summary: str = Field(default="", description="Brief factual summary taken strictly from the snippet.")
    missing_information: List[str] = Field(default_factory=list)


class AuthorDiscoveryExtractionOutput(BaseModel):
    candidates: List[DiscoveredAuthorCandidate] = Field(
        default_factory=list,
        description="Real author candidates explicitly supported by the provided Tavily search results.",
    )
    notes: str = Field(default="", description="Any caveats or limitations in the search results.")


class AuthorResearchOutput(BaseModel):
    author_name: str = Field(default="", description="Verified author name.")
    bio: str = Field(default="", description="Concise factual biography based strictly on retrieved sources.")
    country: str = Field(default="Unknown", description="Explicitly supported country/market, else 'Unknown'.")
    language: str = Field(default="Unknown", description="Explicitly supported primary writing language, else 'Unknown'.")
    genres: List[str] = Field(default_factory=list, description="Fiction genres supported by sources.")
    primary_genre: str = Field(default="Unknown", description="Primary fiction genre supported by evidence.")
    publishing_platforms: List[str] = Field(default_factory=list, description="Explicitly mentioned publishing platforms.")
    published_works: List[str] = Field(default_factory=list, description="Explicitly verified published titles.")
    serial_works_count: Optional[int] = Field(default=None, description="Count of identifiable serialized works, or null.")
    publishing_activity: str = Field(default="Unknown", description="Observed publishing cadence or 'Unknown'.")
    reader_engagement_signals: str = Field(default="", description="Observed public engagement signals.")
    community_presence: str = Field(default="", description="Observed public writing community presence.")
    public_contact_route: str = Field(default="", description="Public professional contact route if explicitly shown.")
    pocket_fm_ugc_fit: str = Field(default="", description="Evidence-based hypothesis on fit for serialized audio-fiction UGC.")
    research_confidence: str = Field(default="low", description="high | medium | low")
    verified_facts: List[str] = Field(default_factory=list, description="Facts directly supported by retrieved sources.")
    ai_hypotheses: List[str] = Field(default_factory=list, description="Reasonable inferences clearly marked as hypotheses.")
    missing_information: List[str] = Field(default_factory=list, description="Important details that could not be verified.")


class CriterionEvidenceAssessment(BaseModel):
    score: Optional[float] = Field(
        default=None,
        ge=0,
        le=100,
        description="0-100 score based strictly on evidence, or null if evidence is unavailable.",
    )
    reason: str = Field(description="Concise reasoning citing only observed evidence or stating what is missing.")
    supporting_evidence: List[str] = Field(default_factory=list, description="Specific facts supporting this score.")
    source_url: str = Field(default="", description="Exact source URL supporting this assessment, if available.")
    confidence: str = Field(default="low", description="high | medium | low | unknown")


class AuthorScoringOutput(BaseModel):
    serial_storytelling_experience: CriterionEvidenceAssessment
    genre_content_fit: CriterionEvidenceAssessment
    language_market_fit: CriterionEvidenceAssessment
    audience_community_engagement: CriterionEvidenceAssessment
    contactability: CriterionEvidenceAssessment
    missing_information: List[str] = Field(default_factory=list)
    recommended_next_action: str = Field(description="Concrete next step for the growth team.")


class MultilingualOutreachOutput(BaseModel):
    subject: str = Field(default="", description="Relevant, natural subject line when appropriate.")
    body: str = Field(description="Natural, personalized outreach message in the requested language.")
    facts_used: List[str] = Field(default_factory=list, description="Exact verified facts referenced in this draft.")
    personalization_note: str = Field(description="Brief explanation of personalization choices and missing info.")
    insufficient_evidence: bool = Field(default=False)


class CommunityClassificationOutput(BaseModel):
    category: str = Field(description="One of the allowed community message categories.")
    recurring_issue_tag: str = Field(default="", description="Short tag for recurring community themes.")
    suggested_response: str = Field(description="Helpful, policy-safe reply grounded strictly in provided docs.")
    source_doc_ids: List[str] = Field(default_factory=list)
    confidence: str = Field(description="high | medium | low")
    needs_escalation: bool = Field(description="True for complaints, payment/legal disputes, or unclear policies.")


class OnboardingGuidanceOutput(BaseModel):
    checklist_items: List[str] = Field(default_factory=list, description="Actionable onboarding steps tailored to this author.")
    missing_information: List[str] = Field(default_factory=list)
    follow_up_recommendation: str = Field(default="")
    draft_message: str = Field(default="", description="Personalized onboarding follow-up draft for human approval.")
    risk_note: str = Field(default="", description="Potential stall risk or escalation note.")


class GrowthInsightsOutput(BaseModel):
    executive_summary: str = Field(default="")
    key_bottlenecks: List[str] = Field(default_factory=list)
    recommended_actions: List[str] = Field(default_factory=list)
    data_limitations: List[str] = Field(default_factory=list)


def _extract_json_text(raw_text: str) -> str:
    text = (raw_text or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def _build_client(api_key: str) -> genai.Client:
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=DEFAULT_TIMEOUT_MS),
    )


def _classify_error(exc: Exception) -> tuple[bool, str]:
    """Return (is_fatal_no_retry, safe_user_message)."""
    err = str(exc)
    low = err.lower()
    if any(tok in low for tok in ("api_key", "api key not valid", "unauthenticated", "permission_denied", "401", "403")):
        return True, "Gemini API authentication failed. Verify your `GEMINI_API_KEY` in Settings, `.env`, or Streamlit Secrets."
    if "not found" in low or "404" in low:
        return True, (
            f"Configured model `{GEMINI_MODEL}` was not found or is unavailable for your API key. "
            "No fallback model is used by design."
        )
    if "quota" in low or "resource_exhausted" in low or "429" in low:
        return False, "Gemini API rate limit or quota exceeded (HTTP 429). Please retry shortly."
    if "timeout" in low or "deadline" in low:
        return False, "Gemini API request timed out. Please retry."
    if "connection" in low or "network" in low or "resolve" in low:
        return False, "Network failure reaching the Gemini API. Check connectivity and retry."
    if "json" in low or "validation" in low:
        return False, f"Gemini returned a malformed structured response that failed Pydantic validation."
    return False, f"Gemini API request failed for `{GEMINI_MODEL}` ({type(exc).__name__})."


def generate_structured_json(
    prompt: str,
    schema_model: Type[BaseModel],
    system_instruction: Optional[str] = None,
    max_retries: int = 3,
    temperature: float = 0.2,
) -> Dict[str, Any]:
    """
    Execute a live structured JSON request against Gemini 3.5 Flash Lite ONLY.
    Never falls back to another model or returns mock data.
    """
    api_key = get_gemini_api_key()
    if not api_key:
        raise GeminiServiceError(
            "GEMINI_API_KEY is not configured. Configure it in `.env`, Streamlit Secrets, "
            "or the Settings page to run AI operations. No mock responses are returned."
        )

    model_name = GEMINI_MODEL
    client = _build_client(api_key)

    config_kwargs: Dict[str, Any] = {
        "response_mime_type": "application/json",
        "response_schema": schema_model,
        "temperature": temperature,
        "automatic_function_calling": types.AutomaticFunctionCallingConfig(disable=True),
    }
    if system_instruction:
        config_kwargs["system_instruction"] = system_instruction

    config = types.GenerateContentConfig(**config_kwargs)

    last_message = ""
    for attempt in range(1, max_retries + 1):
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=config,
            )
            if getattr(response, "parsed", None) is not None and isinstance(response.parsed, BaseModel):
                result = response.parsed.model_dump()
                result["_model_used"] = model_name
                return result

            raw_text = _extract_json_text(getattr(response, "text", "") or "")
            if not raw_text:
                raise GeminiServiceError(f"Gemini `{model_name}` returned an empty response.")

            parsed_json = json.loads(raw_text)
            validated = schema_model.model_validate(parsed_json)
            result = validated.model_dump()
            result["_model_used"] = model_name
            return result

        except GeminiServiceError:
            raise
        except Exception as exc:
            is_fatal, safe_msg = _classify_error(exc)
            last_message = safe_msg
            logger.warning(
                "Gemini call attempt %s/%s failed (model=%s, type=%s)",
                attempt, max_retries, model_name, type(exc).__name__,
            )
            if is_fatal:
                raise GeminiServiceError(safe_msg) from exc
            if attempt < max_retries:
                time.sleep(1.5 * attempt)

    raise GeminiServiceError(f"{last_message} (after {max_retries} attempts)")


def test_gemini_connection(api_key_override: str = "") -> Dict[str, str]:
    """Run a live connectivity check against Gemini 3.5 Flash Lite."""
    api_key = (api_key_override or "").strip().strip('"').strip("'") or get_gemini_api_key()
    if not api_key:
        return {"ok": "false", "message": "GEMINI_API_KEY is not configured."}
    try:
        client = _build_client(api_key)
        resp = client.models.generate_content(
            model=GEMINI_MODEL,
            contents="Reply with OK.",
            config=types.GenerateContentConfig(
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            ),
        )
        text = (getattr(resp, "text", "") or "").strip()
        return {
            "ok": "true",
            "message": f"Connected to `{GEMINI_MODEL}` successfully (response: {text[:40]}).",
        }
    except Exception as exc:
        _, safe_msg = _classify_error(exc)
        logger.warning("Gemini connection test failed (model=%s, type=%s)", GEMINI_MODEL, type(exc).__name__)
        return {"ok": "false", "message": safe_msg}
