"""
Source configuration for the AI insight agent.

Add/remove/edit sources here without touching collector code.
Each source is a dict with at minimum: name, type, provider.
Provider identifies the source for reporting and post metadata; there is no
vendor quota. Business relevance is judged per item against the active profile.

type must be one of: "rss", "github_releases", "arxiv", "hn"
"""

SOURCES = [
    # --- RSS feeds (official blogs / news) ---
    # RSS URLs for AI companies change often. If one breaks, the
    # collector will log a warning and skip it rather than crash --
    # just fix the URL here when that happens.
    {
        # An unofficial mirror provides article metadata and links back to
        # Anthropic. Freshness is monitored because mirrors can stop updating.
        "name": "Anthropic News (unofficial mirror)",
        "type": "rss",
        "provider": "claude",
        "business_priority": "high",
        "url": "https://raw.githubusercontent.com/Olshansk/rss-feeds/main/feeds/feed_anthropic_news.xml",
        "freshness_warning_days": 30,
    },
    {
        "name": "OpenAI News",
        "type": "rss",
        "provider": "openai",
        "business_priority": "high",
        "url": "https://openai.com/news/rss.xml",
    },
    {
        "name": "Hugging Face Blog",
        "type": "rss",
        "provider": "other",
        "business_priority": "medium",
        "url": "https://huggingface.co/blog/feed.xml",
    },
    {
        "name": "AWS Artificial Intelligence Blog",
        "type": "rss",
        "provider": "aws",
        "business_priority": "medium",
        "url": "https://aws.amazon.com/blogs/machine-learning/feed/",
    },
    {
        "name": "Microsoft Copilot Blog",
        "type": "rss",
        "provider": "microsoft",
        "business_priority": "medium",
        "url": "https://www.microsoft.com/en-us/copilot/blog/feed/",
    },
    {
        "name": "Berkeley AI Research (BAIR)",
        "type": "rss",
        "provider": "other",
        "business_priority": "low",
        "url": "https://bair.berkeley.edu/blog/feed.xml",
    },

    # --- GitHub releases (very stable, official, great for tool
    # capability tracking like Ollama, llama.cpp, etc.) ---
    {
        "name": "Ollama releases",
        "type": "github_releases",
        "provider": "ollama",
        "business_priority": "medium",
        "repo": "ollama/ollama",
    },
    {
        "name": "llama.cpp releases",
        "type": "github_releases",
        "provider": "other",
        "business_priority": "medium",
        "repo": "ggml-org/llama.cpp",
    },

    # --- arXiv (stable official API, good for research-driven capabilities) ---
    {
        "name": "arXiv cs.AI recent",
        "type": "arxiv",
        "provider": "other",
        "business_priority": "low",
        "query": "cat:cs.AI",
        "max_results": 15,
    },

    # --- Hacker News (Algolia API, stable, good signal on what's
    # actually getting attention/discussion) ---
    {
        "name": "Hacker News AI discussions",
        "type": "hn",
        "provider": "other",
        "business_priority": "signal",
        "queries": ["AI", "LLM", "Claude", "GPT", "Gemini"],
        "lookback_days": 7,
    },
]

# --- Synthesis stage config ---
# Read from environment, never hardcode a key in this file.
# Set it with: export GEMINI_API_KEY="your-key-here"
import os
from pathlib import Path

# config.py now lives in pipeline/, so the repo root is one level up.
# Every other module should import these rather than computing its own
# Path(__file__).parent -- that would now incorrectly resolve to pipeline/
# instead of the repo root where data/ and _posts/ actually live.
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
POSTS_DIR = BASE_DIR / "_posts"
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

# Selects the reviewed business context for a run. Override per scheduled
# deployment or manual run, for example: CLIENT_PROFILE_ID=b2b-saas.
CLIENT_PROFILE_ID = os.environ.get("CLIENT_PROFILE_ID", "consulting-firm")

# "gemini-flash-latest" is a Google-managed alias. Override with an env var if
# you want a specific model (e.g. during testing, to conserve quota):
#   export GEMINI_MODEL=gemini-2.5-flash-lite
# Verify free-tier quota for your key in aistudio.google.com if synthesis
# calls start failing with 429s.
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")
# Set GEMINI_FALLBACK_MODELS to a comma-separated list, or an empty string to
# disable fallback. Availability and free-tier limits depend on the project.
GEMINI_FALLBACK_MODELS = [
    model.strip() for model in os.environ.get(
        "GEMINI_FALLBACK_MODELS", "gemini-3.5-flash-lite,gemini-3.1-flash-lite"
    ).split(",") if model.strip()
]

# Minimum summary length (characters) for an item to be considered to have
# enough real content to synthesize an insight from, rather than just a
# title. HN items are excluded from synthesis entirely (see synthesize.py)
# since their "summary" field is just points/comments metadata, not content.
MIN_SUMMARY_LENGTH = 100

# Title relevance pre-filter method, runs before enrichment/synthesis so an
# irrelevant item never costs a network fetch or LLM call. "keyword" (free,
# blunter) or "llm" (small quota cost, more nuanced) or "none" (disabled).
# Override to compare methods on real data:
#   export TITLE_FILTER_METHOD=llm
TITLE_FILTER_METHOD = os.environ.get("TITLE_FILTER_METHOD", "keyword")

# Cap on shortlisted items sent to title filtering and synthesis per run.
# Overflow is not marked seen and can return while it remains in a source feed.
MAX_ITEMS_PER_RUN = int(os.environ.get("MAX_ITEMS_PER_RUN", "6"))

# Shadow ranking uses one optional model call over a bounded candidate pool.
# It produces a comparison report and does not affect publishing decisions.
SHADOW_RANKING_ENABLED = os.environ.get("SHADOW_RANKING_ENABLED", "true").lower() == "true"
SHADOW_RANKING_MAX_ITEMS = 20

# Retained for the legacy threshold evaluation; the live shortlist no longer
# rejects candidates solely because their keyword score is below this value.
MIN_SCREENING_SCORE = int(os.environ.get("MIN_SCREENING_SCORE", "4"))

# Even among insights that clear all gates, only publish this many per
# cycle, ranked by confidence (see publish_gate.py). Keeps output volume
# manageable and avoids burning through quota publishing everything at once.
MAX_POSTS_PER_CYCLE = int(os.environ.get("MAX_POSTS_PER_CYCLE", "3"))
