"""Tests for bounded, non-disruptive shadow candidate review."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline.client_profiles import load_profile
from pipeline.ranking_shadow import build_prompt, run_shadow_review, validate_results


class ShadowRankingTests(unittest.TestCase):
    """Keep model output validated and failures isolated from the pipeline."""

    def test_rejects_duplicate_and_missing_ids(self):
        response = {"results": [{"id": 0, "relevance": 3, "reason": "Relevant"},
                                {"id": 0, "relevance": 1, "reason": "Duplicate"}]}
        with self.assertRaises(ValueError):
            validate_results(response, 2)

    def test_prompt_limits_article_text(self):
        profile = load_profile("consulting-firm")
        prompt = json.loads(build_prompt([{"title": "x" * 300, "summary": "y" * 900}], profile))
        self.assertEqual(len(prompt["candidates"][0]["title"]), 250)
        self.assertEqual(len(prompt["candidates"][0]["excerpt"]), 500)

    @patch("pipeline.ranking_shadow.review_candidates")
    def test_report_compares_model_and_deterministic_selection(self, review):
        items = [{"title": "A", "url": "https://example.com/a", "screening_score": 3},
                 {"title": "B", "url": "https://example.com/b", "screening_score": 2}]
        review.return_value = [{"id": 0, "relevance": 1, "reason": "Limited fit"},
                               {"id": 1, "relevance": 3, "reason": "Clear fit"}]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "report.json"
            run_shadow_review(items, items[:1], load_profile("consulting-firm"), path)
            report = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(report["candidates"][0]["title"], "B")
        self.assertFalse(report["candidates"][0]["selected_by_current_shortlist"])
        self.assertTrue(report["candidates"][1]["selected_by_current_shortlist"])

    @patch("pipeline.ranking_shadow.review_candidates", side_effect=RuntimeError("unavailable"))
    def test_failure_does_not_change_or_abort_existing_selection(self, _review):
        items = [{"title": "A", "url": "https://example.com/a"}]
        self.assertIsNone(run_shadow_review(items, items, load_profile("consulting-firm"), "unused.json"))
        self.assertEqual(items[0]["title"], "A")


if __name__ == "__main__":
    unittest.main()
