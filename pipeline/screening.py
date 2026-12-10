"""Cheap, deterministic profile-aware screening before model calls.

The screen ranks all collected candidates using reviewed profile terms and
source priority. It intentionally avoids embeddings and LLM calls so the run
budget is spent on the most promising items instead of collection order.
"""

import re
from datetime import datetime, timezone

from dateutil import parser as dateparser


SOURCE_PRIORITY_SCORES = {"high": 3, "medium": 1, "low": 0}
SIGNAL_ONLY_PRIORITY = "signal"
TERM_MATCH_SCORE = 2


def normalize_text(text):
    """Lowercase and collapse whitespace for simple phrase matching."""
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


def matching_terms(item, profile):
    """Return explicit profile terms found in an item's title or summary."""
    searchable_text = normalize_text(f"{item.get('title', '')} {item.get('summary', '')}")
    return [
        term for term in profile["screening_terms"]
        if re.search(r"(?<!\w)" + re.escape(normalize_text(term)) + r"(?!\w)", searchable_text)
    ]


def score_item(item, profile):
    """Return a score and audit-friendly reasons for one representative item."""
    priority = item.get("business_priority", "medium")
    if priority == SIGNAL_ONLY_PRIORITY:
        return 0, ["signal-only source"]

    matched_terms = matching_terms(item, profile)
    score = SOURCE_PRIORITY_SCORES.get(priority, SOURCE_PRIORITY_SCORES["medium"])
    reasons = [f"{priority}-priority source"]
    for term in matched_terms:
        score += TERM_MATCH_SCORE
        reasons.append(f"matched profile term: {term}")
    return score, reasons


def recency_score(published, now):
    """Boost recent dated items; missing, invalid or future dates get no boost."""
    try:
        date = dateparser.parse(published) if published else None
        if date is None:
            return 0
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        age_days = (now - date).total_seconds() / 86400
    except (ValueError, TypeError, OverflowError):
        return 0
    if 0 <= age_days <= 7:
        return 3
    if 7 < age_days <= 30:
        return 2
    if 30 < age_days <= 90:
        return 1
    return 0


def screen_candidates(items, profile, max_candidates, now=None):
    """Return ``(selected, held)`` after inexpensive, recency-aware ranking.

    Profile matches are ranking signals, not a hard rejection. Community-only
    signals remain excluded; other overflow remains unseen for a future run.
    """
    now = now or datetime.now(timezone.utc)
    eligible = []
    held = []
    for item in items:
        score, reasons = score_item(item, profile)
        screened_item = dict(item)
        screened_item["screening_score"] = score
        screened_item["screening_reasons"] = reasons
        if item.get("business_priority") == SIGNAL_ONLY_PRIORITY or item.get("source_type") == "hn":
            screened_item["screening_status"] = "signal_only"
            held.append(screened_item)
        else:
            boost = recency_score(item.get("published"), now)
            screened_item["screening_score"] += boost
            if boost:
                screened_item["screening_reasons"].append(f"recency boost: {boost}")
            eligible.append(screened_item)

    eligible.sort(key=lambda item: (-item["screening_score"], item.get("title", "").lower()))
    selected = eligible[:max_candidates]
    for item in selected:
        item["screening_status"] = "selected"
    for item in eligible[max_candidates:]:
        item["screening_status"] = "capacity_overflow"
        held.append(item)
    return selected, held
