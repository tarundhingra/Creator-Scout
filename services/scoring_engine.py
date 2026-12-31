"""Explainable, deterministic Python author scoring engine.

Gemini 3.5 Flash Lite evaluates evidence and returns criterion scores (or null).
Python ALWAYS calculates:
    - Weighted final score (or provisional score when evidence is partial)
    - Weighted evidence coverage (%)
    - Ranking eligibility (>= 70% coverage AND genre_content_fit AND language_market_fit)
    - Priority category (High / Medium / Low / Provisional)

No heuristic or mock fallback evaluator exists — live AI scoring requires Gemini 3.5 Flash Lite.
"""

from typing import Any, Dict, List, Optional, Tuple

from config.settings import (
    DEFAULT_PRIORITY_THRESHOLDS,
    DEFAULT_SCORING_WEIGHTS,
    MIN_EVIDENCE_COVERAGE_FOR_RANKING,
    REQUIRED_CRITERIA_FOR_RANKING,
    SCORING_CRITERIA,
)


def validate_weights(weights: Dict[str, float]) -> Tuple[bool, str]:
    """Validate that all 5 scoring criteria exist, are non-negative, and total exactly 100%."""
    if not weights:
        return False, "Weights dictionary is empty."

    missing = [k for k in SCORING_CRITERIA if k not in weights]
    if missing:
        return False, f"Missing criteria: {', '.join(missing)}."

    total = 0.0
    for key in SCORING_CRITERIA:
        try:
            val = float(weights[key])
        except (TypeError, ValueError):
            return False, f"Weight for '{key}' must be numeric."
        if val < 0:
            return False, f"Weight for '{key}' cannot be negative."
        total += val

    if abs(total - 100.0) > 1e-3:
        return False, f"Weights must total exactly 100% (currently {total:.2f}%)."

    return True, "Valid weights totaling 100%."


def calculate_author_score(
    criterion_scores: Dict[str, Optional[float]],
    weights: Optional[Dict[str, float]] = None,
    high_threshold: float = DEFAULT_PRIORITY_THRESHOLDS["high"],
    medium_threshold: float = DEFAULT_PRIORITY_THRESHOLDS["medium"],
    min_evidence_coverage: float = MIN_EVIDENCE_COVERAGE_FOR_RANKING,
) -> Dict[str, Any]:
    """
    Deterministically calculate an author's score and evidence coverage.

    Missing criteria MUST be represented as None (Unknown), NOT 0.
    """
    active_weights = weights or DEFAULT_SCORING_WEIGHTS
    valid, err = validate_weights(active_weights)
    if not valid:
        raise ValueError(err)

    weighted_numerator = 0.0
    available_weight = 0.0
    missing_criteria: List[str] = []
    sanitized_scores: Dict[str, Optional[float]] = {}

    for key in SCORING_CRITERIA:
        w = float(active_weights[key])
        raw = criterion_scores.get(key)
        if raw is None or raw == "":
            sanitized_scores[key] = None
            missing_criteria.append(key)
        else:
            score_val = max(0.0, min(100.0, float(raw)))
            sanitized_scores[key] = round(score_val, 1)
            weighted_numerator += score_val * (w / 100.0)
            available_weight += w

    evidence_coverage = round(available_weight, 1)

    if available_weight <= 0:
        return {
            "criterion_scores": sanitized_scores,
            "final_score": None,
            "evidence_coverage": 0.0,
            "is_provisional": True,
            "ranking_eligible": False,
            "priority_category": "Insufficient Evidence",
            "missing_criteria": missing_criteria,
            "confidence_assessment": "None — no scored criteria available",
        }

    if available_weight < 100.0 - 1e-6:
        final_score = round((weighted_numerator / (available_weight / 100.0)), 1)
        is_provisional = True
    else:
        final_score = round(weighted_numerator, 1)
        is_provisional = False

    has_required = all(sanitized_scores.get(req) is not None for req in REQUIRED_CRITERIA_FOR_RANKING)
    ranking_eligible = (evidence_coverage >= float(min_evidence_coverage)) and has_required

    if not ranking_eligible:
        priority_category = "Provisional (Needs Evidence)"
    elif final_score >= float(high_threshold):
        priority_category = "High Priority"
    elif final_score >= float(medium_threshold):
        priority_category = "Medium Priority"
    else:
        priority_category = "Low Priority"

    if evidence_coverage >= 90 and has_required:
        confidence = "High"
    elif evidence_coverage >= 70 and has_required:
        confidence = "Medium"
    else:
        confidence = "Low"

    return {
        "criterion_scores": sanitized_scores,
        "final_score": final_score,
        "evidence_coverage": evidence_coverage,
        "is_provisional": is_provisional,
        "ranking_eligible": ranking_eligible,
        "priority_category": priority_category,
        "missing_criteria": missing_criteria,
        "confidence_assessment": confidence,
    }


def build_evaluation_report(scored_authors: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Generate a summary consistency report across genuinely scored authors."""
    total = len(scored_authors)
    if total == 0:
        return {
            "total": 0,
            "ranking_eligible": 0,
            "provisional_count": 0,
            "high_priority": 0,
            "medium_priority": 0,
            "low_priority": 0,
            "avg_score": None,
            "avg_coverage": 0.0,
            "human_review_cases": [],
        }

    ranking_eligible = [a for a in scored_authors if a.get("ranking_eligible")]
    provisional = [a for a in scored_authors if a.get("is_provisional")]
    high = [a for a in scored_authors if a.get("priority_category") == "High Priority"]
    medium = [a for a in scored_authors if a.get("priority_category") == "Medium Priority"]
    low = [a for a in scored_authors if a.get("priority_category") == "Low Priority"]
    valid_scores = [a["final_score"] for a in scored_authors if a.get("final_score") is not None]
    coverages = [float(a.get("evidence_coverage", 0.0)) for a in scored_authors]

    human_review = [
        {
            "author_name": a.get("author_name", "Unknown"),
            "country": a.get("country", "Unknown"),
            "score": a.get("final_score"),
            "coverage": a.get("evidence_coverage"),
            "priority": a.get("priority_category"),
            "reason": (
                "Below 70% evidence coverage or missing genre/language fit"
                if not a.get("ranking_eligible")
                else "Marked provisional due to partial evidence"
            ),
        }
        for a in scored_authors
        if (not a.get("ranking_eligible")) or a.get("is_provisional")
    ]

    return {
        "total": total,
        "ranking_eligible": len(ranking_eligible),
        "provisional_count": len(provisional),
        "high_priority": len(high),
        "medium_priority": len(medium),
        "low_priority": len(low),
        "avg_score": round(sum(valid_scores) / len(valid_scores), 1) if valid_scores else None,
        "avg_coverage": round(sum(coverages) / len(coverages), 1) if coverages else 0.0,
        "human_review_cases": human_review,
    }
