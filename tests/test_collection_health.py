"""Test source freshness and failure reporting with no network requests."""

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch
import sys

# The collection boundary is mocked, so feedparser is not needed for these
# tests when the developer has not installed all runtime dependencies locally.
with patch.dict(sys.modules, {"feedparser": MagicMock()}):
    from pipeline import collect


class CollectionHealthTests(unittest.TestCase):
    """A failed feed must remain distinguishable from a successful empty feed."""

    def test_collection_records_success_empty_and_error(self):
        sources = [{"name": "working", "freshness_warning_days": 30}, {"name": "empty"}, {"name": "broken"}]
        article = {"source": "working", "published": "2026-01-02T00:00:00Z"}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(collect, "SOURCES", sources), \
                 patch.object(collect, "DATA_DIR", root / "raw"), \
                 patch.object(collect, "HEALTH_DIR", root / "health"), \
                 patch.object(collect, "collect_source", side_effect=[[article], [], TimeoutError("offline")]):
                _, items = collect.run_collection()
            report_path = next((root / "health").glob("*.json"))
            report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(items, [article])
        self.assertEqual(report["working"]["status"], "ok")
        self.assertEqual(report["working"]["newest_published"], "2026-01-02T00:00:00+00:00")
        self.assertIn(report["working"]["freshness"], {"recent", "stale"})
        self.assertEqual(report["empty"]["status"], "empty")
        self.assertEqual(report["broken"]["status"], "error")
        self.assertEqual(report["broken"]["error"], "TimeoutError")

    def test_invalid_and_future_dates_are_not_reported_as_fresh(self):
        items = [{"published": "invalid"}, {"published": "2999-01-01T00:00:00Z"}]
        self.assertIsNone(collect.newest_publication(items))

    def test_freshness_distinguishes_stale_recent_and_unknown(self):
        # A successful HTTP response alone does not prove a mirror is current.
        now = datetime(2026, 12, 17, tzinfo=timezone.utc)
        self.assertEqual(collect.source_freshness("2026-10-18T00:00:00+00:00", now, 30), "stale")
        self.assertEqual(collect.source_freshness("2026-12-15T00:00:00+00:00", now, 30), "recent")
        self.assertEqual(collect.source_freshness(None, now, 30), "unknown")
        self.assertEqual(collect.source_freshness(None, now, None), "not_configured")


if __name__ == "__main__":
    unittest.main()
