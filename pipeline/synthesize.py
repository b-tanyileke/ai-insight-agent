"""
Synthesis stage -- turns new items into structured insights using Gemini.

Design principles (directly from earlier discussion):
1. Grounding: the model receives only structured evidence whose excerpts have
   been checked against the source article by ``evidence.py``.
2. Content sufficiency and evidence extraction are isolated in ``evidence.py``
   so this module focuses only on business interpretation.
3. Every insight keeps collector-supplied source metadata rather than trusting
   the model to echo a citation correctly.
"""

import json
import logging
import time

from pipeline.client_profiles import load_profile
from pipeline.config import CLIENT_PROFILE_ID, DATA_DIR
from pipeline.critique import critique_insight
from pipeline.evidence import extract_evidence
from pipeline.llm_client import ModelResponseError, call_gemini_raw, parse_json_response
from pipeline.title_filter import passes_title_filter
import requests

logger = logging.getLogger("synthesize")

SYSTEM_INSTRUCTION = """You are a careful business-technology analyst. You will be given \
details about ONE specific AI-related development (a blog post, paper, or release). \
Your job is to assess it and, if genuinely significant, explain its business relevance.

STRICT RULES:
- Use ONLY the information provided below. Do not add facts, statistics, dates, or \
capabilities you were not given. If you don't know something, say so rather than \
guessing.
- Do not invent cost or value figures. If you can't estimate honestly from the given \
information, say the estimate is uncertain and explain the reasoning qualitatively \
instead of making up a number.
- Respond with ONLY a single JSON object, no markdown fences, no preamble, matching \
exactly this schema:

{
  "significant": true or false,
  "confidence": "confirmed" | "early-signal" | "speculative",
  "what_it_is": "plain description, 1-3 sentences",
  "business_use_case": "specific practice/role this affects and how, 1-3 sentences",
  "estimated_value": "qualitative or rough-range value framing, honest about uncertainty",
  "implementation": "what it would actually take to try this: effort, prerequisites",
  "reasoning": "why you judged it significant or not, 1 sentence"
}

If the item is NOT significant (e.g. too minor, too vague, not actually business-relevant, \
or you don't have enough information to say anything substantive), set "significant": false \
and keep the other fields short/empty -- do not pad them out with speculation."""


def format_profile_context(profile):
    """Format reviewed client context without adding facts beyond the profile."""
    return (
        f"Client profile: {profile['name']} ({profile['id']})\n"
        f"Business type: {profile['business_type']}\n"
        f"Industry: {profile['industry']}\n"
        f"Geography: {profile['geography']}\n"
        f"AI maturity: {profile['ai_maturity']}\n"
        f"Strategic priorities: {'; '.join(profile['strategic_priorities'])}\n"
        f"Target functions: {'; '.join(profile['target_functions'])}\n"
        f"Approved vendors: {'; '.join(profile['approved_vendors'])}\n"
        f"Data sensitivity: {'; '.join(profile['data_sensitivity'])}\n"
        f"Regulatory considerations: {'; '.join(profile['regulatory_considerations'])}"
    )


def build_user_prompt(item, evidence, profile):
    """Build a business-analysis prompt using evidence and reviewed client context."""
    claims = "\n".join(
        f"- Claim: {claim['claim']}\n  Supporting excerpt: {claim['excerpt']}"
        for claim in evidence["claims"]
    )
    return (
        f"Title: {item.get('title', '')}\n"
        f"Source: {item.get('source', '')}\n"
        f"Provider: {item.get('provider', '')}\n"
        f"Published: {item.get('published', 'unknown')}\n"
        f"URL: {item.get('url', '')}\n"
        f"Evidence summary: {evidence.get('summary', '')}\n"
        f"Verified claims:\n{claims}"
        f"\n\nClient context:\n{format_profile_context(profile)}\n\n"
        "Tailor the business use case and implementation to this profile. If the "
        "development does not fit its priorities, functions, vendor constraints, "
        "or risk context, set significant to false."
    )


def call_gemini(user_prompt):
    """Return a validated writer response or raise a retryable processing error."""
    text = call_gemini_raw(SYSTEM_INSTRUCTION, user_prompt, temperature=0.2)
    result = parse_json_response(text)
    if not isinstance(result, dict) or type(result.get("significant")) is not bool:
        raise ModelResponseError("Writer response must include a boolean significance decision")
    if result["significant"]:
        fields = ("what_it_is", "business_use_case", "estimated_value", "implementation", "reasoning")
        if (result.get("confidence") not in {"confirmed", "early-signal", "speculative"}
                or any(not isinstance(result.get(field), str) or not result[field].strip() for field in fields)):
            raise ModelResponseError("Significant writer response is missing required fields")
    return result


def build_revision_prompt(item, evidence, profile, draft, feedback):
    """Ask the existing insight writer for one evidence-bound revision."""
    prompt = build_user_prompt(item, evidence, profile)
    prior_draft = json.dumps(draft, ensure_ascii=False)
    return (
        f"{prompt}\n\nOriginal draft:\n{prior_draft}\n\n"
        f"Editor feedback: {feedback}\n"
        "Revise the draft once. Keep the required JSON schema and use only the verified evidence."
    )


def synthesize_item(item, profile=None, retry_delay=4):
    """Synthesize one item into an insight dict, or return None if skipped/failed."""
    profile = profile or load_profile(CLIENT_PROFILE_ID)
    title_ok, title_reason = passes_title_filter(item)
    if not title_ok:
        logger.info("Skipping (title filter) [%s]: %s", title_reason, item.get("title", "")[:60])
        return None

    try:
        evidence = extract_evidence(item)
    except (ModelResponseError, KeyError, IndexError) as e:
        logger.warning("Could not process evidence for '%s': %s", item.get("title", "")[:60], type(e).__name__)
        raise
    except requests.RequestException as e:
        logger.warning("Evidence request failed for '%s': %s", item.get("title", "")[:60], e)
        raise

    if not evidence:
        return None

    prompt = build_user_prompt(item, evidence, profile)
    try:
        result = call_gemini(prompt)
    except requests.exceptions.HTTPError as e:
        logger.warning("Gemini call failed for '%s': %s", item.get("title", "")[:60], e)
        raise
    except (ModelResponseError, KeyError, IndexError) as e:
        logger.warning("Could not process writer response for '%s': %s", item.get("title", "")[:60], type(e).__name__)
        raise

    if not result.get("significant"):
        logger.info("Not significant: %s", item.get("title", "")[:60])
        return None

    # The critic has no publishing authority, but a rejected or malformed
    # review blocks this draft before it reaches the existing publish gate.
    try:
        critique = critique_insight(result, evidence, profile)
        if critique and critique["decision"] == "revise":
            revised = call_gemini(build_revision_prompt(item, evidence, profile, result, critique["feedback"]))
            if not revised.get("significant"):
                logger.info("Revision no longer significant: %s", item.get("title", "")[:60])
                return None
            final_critique = critique_insight(revised, evidence, profile)
            if not final_critique or final_critique["decision"] != "approve":
                logger.info("Revision not approved: %s", item.get("title", "")[:60])
                return None
            result = revised
            critique = {"initial": critique, "final": final_critique, "revision_applied": True}
        elif not critique or critique["decision"] != "approve":
            logger.info("Critic rejected insight: %s", item.get("title", "")[:60])
            return None
        else:
            critique = {"final": critique, "revision_applied": False}
    except (ModelResponseError, KeyError, IndexError) as e:
        logger.warning("Could not process critic response for '%s': %s", item.get("title", "")[:60], type(e).__name__)
        raise
    except requests.RequestException as e:
        logger.warning("Critic request failed for '%s': %s", item.get("title", "")[:60], e)
        raise

    # Splice in the REAL source data -- never trust the model to echo it back.
    result["source_url"] = item.get("url", "")
    result["source_name"] = item.get("source", "")
    result["provider"] = item.get("provider", "")
    result["published"] = item.get("published", "")
    result["title"] = item.get("title", "")
    result["content_enriched"] = evidence["content_enriched"]
    result["evidence"] = evidence
    result["critique"] = critique
    # Store only display-safe profile identity; the detailed context remains in
    # the reviewed profile file and is not copied into a public blog post.
    result["client_profile_id"] = profile["id"]
    result["client_profile_name"] = profile["name"]
    # Screening is internal audit metadata, not part of the public post body.
    result["screening"] = {
        "score": item.get("screening_score"),
        "reasons": item.get("screening_reasons", []),
    }
    # Clustering may attach related coverage. It is displayed separately from
    # evidence because this draft was grounded only in the representative.
    result["related_sources"] = item.get("related_sources", [])

    logger.info("Insight generated [%s/%s]: %s", result["provider"], result["confidence"], result["title"][:60])
    return result


def synthesize_items(items, delay_between_calls=4, profile=None):
    """Synthesize a list of new items. Sleeps between calls to stay safely
    under Gemini free-tier RPM limits (~15/min as of mid-2026 -- check
    aistudio.google.com for your key's current limit)."""
    profile = profile or load_profile(CLIENT_PROFILE_ID)
    insights = []
    for i, item in enumerate(items):
        insight = synthesize_item(item, profile=profile)
        if insight:
            insights.append(insight)
        if i < len(items) - 1:
            time.sleep(delay_between_calls)
    return insights


if __name__ == "__main__":
    import sys
    from pathlib import Path
    from .config import GEMINI_API_KEY

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

    if not GEMINI_API_KEY:
        print('GEMINI_API_KEY not set. Run: export GEMINI_API_KEY="your-key-here"')
        sys.exit(1)

    raw_dir = DATA_DIR / "raw"
    raw_files = sorted(raw_dir.glob("*.json"))
    if not raw_files:
        print("No raw collection files found -- run collect.py first.")
        sys.exit(1)

    with open(raw_files[-1], "r", encoding="utf-8") as f:
        items = json.load(f)

    print(f"Testing synthesis on {min(3, len(items))} items from {raw_files[-1].name} (capped for a quick test)...")
    insights = synthesize_items(items[:3])

    out_dir = DATA_DIR / "processed"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "test_insights.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(insights, f, indent=2, ensure_ascii=False)

    print(f"\n{len(insights)} insight(s) generated. Written to {out_path}")
    for insight in insights:
        print(f"\n--- {insight['title'][:70]}")
        print(f"    confidence: {insight['confidence']}")
        print(f"    use case: {insight['business_use_case'][:100]}")
