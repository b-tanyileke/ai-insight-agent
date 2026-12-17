"""Verify shortlist decisions preserve retryable items in pipeline state."""

import unittest
import sys
from unittest.mock import MagicMock, patch

from pipeline import client_profiles

# Collection is mocked in these tests, so RSS parsing is not needed to import
# the orchestrator in a local environment without the optional runtime setup.
with patch.dict(sys.modules, {"feedparser": MagicMock()}):
    import run_pipeline


class ShortlistPipelineTests(unittest.TestCase):
    """Exercise orchestration without network calls or writing state files."""

    @patch.object(run_pipeline, "report_source_health")
    @patch.object(run_pipeline, "save_seen")
    @patch.object(run_pipeline, "load_seen", return_value={})
    @patch.object(run_pipeline, "synthesize_items", return_value=[])
    @patch.object(run_pipeline, "load_profile")
    @patch.object(run_pipeline, "run_collection")
    @patch.object(run_pipeline, "MAX_ITEMS_PER_RUN", 1)
    def test_unselected_candidate_is_not_marked_seen(self, collect, profile, synthesize, _load, save, _report):
        # Two candidates compete for one slot; only the chosen article becomes
        # seen after successful synthesis, leaving overflow for a future run.
        collect.return_value = (None, [
            {"title": "Proposal assistant", "url": "https://example.com/one", "source": "Example", "summary": "", "business_priority": "high"},
            {"title": "Other update", "url": "https://example.com/two", "source": "Example", "summary": "", "business_priority": "high"},
        ])
        profile.return_value = client_profiles.load_profile("consulting-firm")
        run_pipeline.run()
        self.assertEqual(len(synthesize.call_args.args[0]), 1)
        saved = save.call_args.args[0]
        self.assertIn("https://example.com/one", saved)
        self.assertNotIn("https://example.com/two", saved)

    @patch.object(run_pipeline, "save_seen")
    @patch.object(run_pipeline, "load_seen", return_value={})
    @patch.object(run_pipeline, "synthesize_items")
    @patch.object(run_pipeline, "load_profile")
    @patch.object(run_pipeline, "run_collection")
    @patch.object(run_pipeline, "SHADOW_RANKING_ENABLED", False)
    def test_model_failure_does_not_mark_selected_candidate_seen(self, collect, profile, synthesize, _load, save):
        # A malformed model response must abort before selected URLs are saved.
        from pipeline.llm_client import ModelResponseError

        collect.return_value = (None, [
            {"title": "Proposal assistant", "url": "https://example.com/one", "source": "Example", "summary": "", "business_priority": "high"},
        ])
        profile.return_value = client_profiles.load_profile("consulting-firm")
        synthesize.side_effect = ModelResponseError("invalid output")
        with self.assertRaises(ModelResponseError):
            run_pipeline.run()
        self.assertNotIn("https://example.com/one", save.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
