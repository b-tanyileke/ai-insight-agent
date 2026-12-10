"""Tests for recent, deduplicated Hacker News discovery results."""

import sys
import time
import unittest
from unittest.mock import MagicMock, Mock, patch

# HN collection does not use feedparser, so the tests can run without it.
with patch.dict(sys.modules, {"feedparser": MagicMock()}):
    from pipeline import collectors


class HackerNewsCollectorTests(unittest.TestCase):
    """Search terms independently without losing the source's signal-only role."""

    def test_merges_queries_deduplicates_and_filters_old_or_quiet_items(self):
        now = int(time.time())
        popular = {"objectID": "1", "url": "https://example.com/a", "title": "AI", "created_at_i": now - 60, "created_at": "2026-12-10T00:00:00Z", "points": 30}
        old = {**popular, "objectID": "2", "url": "https://example.com/old", "created_at_i": now - 8 * 86400}
        quiet = {**popular, "objectID": "3", "url": "https://example.com/quiet", "points": 1}
        responses = []
        for hits in ([popular, old, quiet], [popular]):
            response = Mock()
            response.json.return_value = {"hits": hits}
            responses.append(response)
        source = {"name": "HN", "provider": "other", "queries": ["AI", "GPT"], "lookback_days": 7}
        with patch.object(collectors.requests, "get", side_effect=responses) as get:
            items = collectors.collect_hn(source)
        self.assertEqual([item["url"] for item in items], ["https://example.com/a"])
        self.assertEqual([call.kwargs["params"]["query"] for call in get.call_args_list], ["AI", "GPT"])
        self.assertIn("created_at_i>", get.call_args.kwargs["params"]["numericFilters"])

    def test_partial_failure_retains_successful_query(self):
        response = Mock()
        response.json.return_value = {"hits": []}
        source = {"name": "HN", "provider": "other", "queries": ["AI", "GPT"]}
        with patch.object(collectors.requests, "get", side_effect=[collectors.requests.Timeout(), response]):
            self.assertEqual(collectors.collect_hn(source), [])

    def test_all_query_failures_are_reported(self):
        source = {"name": "HN", "provider": "other", "queries": ["AI", "GPT"]}
        with patch.object(collectors.requests, "get", side_effect=collectors.requests.Timeout()):
            with self.assertRaises(RuntimeError):
                collectors.collect_hn(source)


if __name__ == "__main__":
    unittest.main()
