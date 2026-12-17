"""
Entry point for the collection stage.

Run standalone: python -m pipeline.collect
(module invocation, run from the repo root, needed now that this file
lives inside the pipeline/ package)
Writes one JSON file per run to data/raw/<timestamp>.json containing
every item pulled from every source that cycle (pre-dedup, pre-filter --
that happens in the next stage).
"""

import json
import logging
from datetime import datetime, timedelta, timezone

from dateutil import parser as dateparser

from pipeline.config import SOURCES, DATA_DIR as BASE_DATA_DIR
from pipeline.collectors import collect_source

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("collect")

DATA_DIR = BASE_DATA_DIR / "raw"
HEALTH_DIR = BASE_DATA_DIR / "processed"


def newest_publication(items):
    """Return the latest valid, non-future publication time in UTC, if known."""
    dates = []
    now = datetime.now(timezone.utc)
    for item in items:
        try:
            published = dateparser.parse(item.get("published") or "")
            if published.tzinfo is None:
                published = published.replace(tzinfo=timezone.utc)
            published = published.astimezone(timezone.utc)
            if published <= now:
                dates.append(published)
        except (ValueError, TypeError, OverflowError):
            continue
    return max(dates).isoformat() if dates else None


def source_freshness(newest, checked_at, warning_days):
    """Assess optional source freshness without treating quiet feeds as errors."""
    if warning_days is None:
        return "not_configured"
    if not newest:
        return "unknown"
    return "stale" if checked_at - dateparser.isoparse(newest) > timedelta(days=warning_days) else "recent"


def run_collection():
    all_items = []
    source_results = {}

    for source in SOURCES:
        check_time = datetime.now(timezone.utc)
        checked_at = check_time.isoformat()
        try:
            items = collect_source(source)
            source_results[source["name"]] = {
                "status": "ok" if items else "empty",
                "checked_at": checked_at,
                "count": len(items),
                "newest_published": newest_publication(items),
                "error": None,
            }
            result = source_results[source["name"]]
            result["freshness"] = source_freshness(
                result["newest_published"], check_time, source.get("freshness_warning_days")
            )
            if result["freshness"] == "stale":
                logger.warning("Source %s may be stale: newest item %s", source["name"], result["newest_published"])
        except Exception as exc:
            # Capture the exception class without leaking request URLs or keys.
            items = []
            source_results[source["name"]] = {
                "status": "error", "checked_at": checked_at, "count": 0,
                "newest_published": None, "error": type(exc).__name__,
                "freshness": "unknown",
            }
            logger.warning("Collection failed for %s: %s", source["name"], type(exc).__name__)
        all_items.extend(items)

    # Summary -- makes it obvious at a glance which sources are healthy
    logger.info("--- Collection summary ---")
    for name, result in source_results.items():
        logger.info("  %s: status=%s count=%d newest=%s freshness=%s error=%s", name,
                    result["status"], result["count"], result["newest_published"], result["freshness"], result["error"])
    logger.info("Total raw items collected: %d", len(all_items))

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_path = DATA_DIR / f"{timestamp}.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(all_items, f, indent=2, ensure_ascii=False)

    # Save health separately even when every source returns empty or fails.
    HEALTH_DIR.mkdir(parents=True, exist_ok=True)
    with open(HEALTH_DIR / f"collection_health_{timestamp}.json", "w", encoding="utf-8") as f:
        json.dump(source_results, f, indent=2, ensure_ascii=False)

    logger.info("Wrote %s", out_path)
    return out_path, all_items


if __name__ == "__main__":
    run_collection()
