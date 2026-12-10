"""
Collector functions -- one per source type.

Every collector returns a list of normalized item dicts:
    {
        "title": str,
        "url": str,
        "summary": str,       # short description/abstract, may be empty
        "source": str,        # human-readable source name, e.g. "OpenAI News"
        "provider": str,      # claude / openai / google / meta / ollama / other
        "published": str,     # ISO 8601 date string, best-effort
        "source_type": str,   # rss / github_releases / arxiv / hn
    }

Design principle: a broken source should never crash the whole run.
The collection entry point catches failures per source, records the error,
and continues collecting the remaining sources.
"""

import logging
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import feedparser
import requests
from dateutil import parser as dateparser

logger = logging.getLogger("collectors")

REQUEST_TIMEOUT = 15
USER_AGENT = "ai-insight-agent/0.1 (personal research project)"


def _safe_date(raw):
    """Best-effort ISO date parsing. Returns None if unparseable."""
    if not raw:
        return None
    try:
        return dateparser.parse(raw).isoformat()
    except (ValueError, TypeError):
        return None


def collect_rss(source):
    """Fetch and normalize an RSS/Atom feed."""
    try:
        resp = requests.get(
            source["url"], timeout=REQUEST_TIMEOUT, headers={"User-Agent": USER_AGENT}
        )
        resp.raise_for_status()
        parsed = feedparser.parse(resp.content)

        if parsed.bozo and not parsed.entries:
            # bozo=True just means "not strictly well-formed XML" -- lots
            # of real-world feeds trip this. Only treat it as a failure
            # if we also got zero usable entries out of it.
            raise ValueError(f"feed did not parse: {parsed.bozo_exception}")

        items = []
        for entry in parsed.entries:
            items.append({
                "title": entry.get("title", "").strip(),
                "url": entry.get("link", "").strip(),
                "summary": entry.get("summary", "").strip(),
                "source": source["name"],
                "provider": source["provider"],
                "published": _safe_date(entry.get("published", entry.get("updated"))),
                "source_type": "rss",
            })
        logger.info("RSS [%s]: %d items", source["name"], len(items))
        return items

    except Exception as e:
        logger.warning("RSS [%s] failed: %s", source["name"], e)
        raise


def collect_github_releases(source):
    """Fetch recent releases for a GitHub repo (public API, no auth needed
    for low request volumes, but rate-limited to 60 req/hour unauthenticated)."""
    try:
        url = f"https://api.github.com/repos/{source['repo']}/releases"
        resp = requests.get(
            url,
            timeout=REQUEST_TIMEOUT,
            headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
            params={"per_page": 10},
        )
        resp.raise_for_status()
        releases = resp.json()

        items = []
        for r in releases:
            if r.get("draft"):
                continue
            items.append({
                "title": f"{source['repo']} {r.get('tag_name', '')}: {r.get('name') or r.get('tag_name', '')}".strip(),
                "url": r.get("html_url", ""),
                "summary": (r.get("body") or "")[:1000],
                "source": source["name"],
                "provider": source["provider"],
                "published": _safe_date(r.get("published_at")),
                "source_type": "github_releases",
            })
        logger.info("GitHub releases [%s]: %d items", source["name"], len(items))
        return items

    except Exception as e:
        logger.warning("GitHub releases [%s] failed: %s", source["name"], e)
        raise


def collect_arxiv(source):
    """Query the arXiv API for recent papers matching a category/search query."""
    try:
        url = "http://export.arxiv.org/api/query"
        resp = requests.get(
            url,
            timeout=REQUEST_TIMEOUT,
            headers={"User-Agent": USER_AGENT},
            params={
                "search_query": source["query"],
                "sortBy": "submittedDate",
                "sortOrder": "descending",
                "max_results": source.get("max_results", 15),
            },
        )
        resp.raise_for_status()

        ns = {"atom": "http://www.w3.org/2005/Atom"}
        root = ET.fromstring(resp.content)

        items = []
        for entry in root.findall("atom:entry", ns):
            title_el = entry.find("atom:title", ns)
            summary_el = entry.find("atom:summary", ns)
            id_el = entry.find("atom:id", ns)
            published_el = entry.find("atom:published", ns)

            items.append({
                "title": (title_el.text or "").strip().replace("\n", " ") if title_el is not None else "",
                "url": (id_el.text or "").strip() if id_el is not None else "",
                "summary": (summary_el.text or "").strip().replace("\n", " ")[:1000] if summary_el is not None else "",
                "source": source["name"],
                "provider": source["provider"],
                "published": _safe_date(published_el.text if published_el is not None else None),
                "source_type": "arxiv",
            })
        logger.info("arXiv [%s]: %d items", source["name"], len(items))
        return items

    except Exception as e:
        logger.warning("arXiv [%s] failed: %s", source["name"], e)
        raise


def collect_hn(source):
    """Search each HN keyword separately, keeping recent, discussed stories."""
    url = "https://hn.algolia.com/api/v1/search_by_date"
    cutoff = int((datetime.now(timezone.utc) - timedelta(days=source.get("lookback_days", 7))).timestamp())
    items = []
    seen_ids, seen_urls = set(), set()
    failures = 0
    queries = source["queries"]
    for query in queries:
        try:
            response = requests.get(
                url, timeout=REQUEST_TIMEOUT, headers={"User-Agent": USER_AGENT},
                params={"query": query, "tags": "story", "hitsPerPage": 100,
                        "numericFilters": f"created_at_i>{cutoff}"},
            )
            response.raise_for_status()
            hits = response.json()["hits"]
        except (requests.RequestException, ValueError, KeyError) as exc:
            failures += 1
            logger.warning("HN query '%s' failed (%s)", query, type(exc).__name__)
            continue

        for hit in hits:
            # Enforce the window ourselves as well as requesting an API filter.
            if not isinstance(hit.get("created_at_i"), int) or hit["created_at_i"] <= cutoff:
                continue
            if (hit.get("points") or 0) < 20 and (hit.get("num_comments") or 0) < 10:
                continue
            story_id = str(hit.get("objectID") or "")
            story_url = hit.get("url") or (f"https://news.ycombinator.com/item?id={story_id}" if story_id else "")
            if not story_url or (story_id and story_id in seen_ids) or story_url in seen_urls:
                continue
            seen_ids.add(story_id)
            seen_urls.add(story_url)
            items.append({
                "title": (hit.get("title") or "").strip(), "url": story_url,
                "summary": f"{hit.get('points', 0)} points, {hit.get('num_comments', 0)} comments on HN",
                "source": source["name"], "provider": source["provider"],
                "published": _safe_date(hit.get("created_at")), "source_type": "hn",
            })

    if failures == len(queries):
        raise RuntimeError("All Hacker News search queries failed")
    if failures:
        logger.warning("HN [%s]: %d of %d queries failed; results are partial", source["name"], failures, len(queries))
    logger.info("HN [%s]: %d recent items", source["name"], len(items))
    return items


COLLECTORS = {
    "rss": collect_rss,
    "github_releases": collect_github_releases,
    "arxiv": collect_arxiv,
    "hn": collect_hn,
}


def collect_source(source):
    """Dispatch a single source dict to its collector function."""
    collector = COLLECTORS.get(source["type"])
    if not collector:
        raise ValueError(f"Unknown source type '{source['type']}' for {source['name']}")
    items = collector(source)
    # The source owns this editorial signal, so attach it centrally rather
    # than repeating the field in every collector's normalized item shape.
    for item in items:
        item["business_priority"] = source.get("business_priority", "medium")
    return items
