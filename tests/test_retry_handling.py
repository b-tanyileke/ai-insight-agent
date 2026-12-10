"""Check that temporary model failures are retried and remain visible."""

import unittest
from unittest.mock import Mock, patch

import requests

from pipeline.llm_client import call_gemini_raw
from pipeline.synthesize import synthesize_item


class RetryHandlingTests(unittest.TestCase):
    """A failed model service must not be confused with an irrelevant item."""

    @patch("pipeline.llm_client.time.sleep")
    @patch("pipeline.llm_client.requests.post")
    @patch("pipeline.llm_client.GEMINI_API_KEY", "test-key")
    def test_temporary_503_retries_and_succeeds(self, post, sleep):
        response = Mock(status_code=503)
        error = requests.HTTPError("unavailable", response=response)
        success = Mock()
        success.json.return_value = {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}
        post.side_effect = [error, success]
        self.assertEqual(call_gemini_raw("system", "prompt"), "ok")
        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(1)

    @patch("pipeline.synthesize.extract_evidence", side_effect=requests.ConnectionError("offline"))
    @patch("pipeline.synthesize.passes_title_filter", return_value=(True, "test"))
    def test_evidence_failure_propagates_to_pipeline(self, _filter, _evidence):
        # The caller must see the failure before it marks selected items seen.
        with self.assertRaises(requests.ConnectionError):
            synthesize_item({"title": "Example"}, profile={"id": "example"})


if __name__ == "__main__":
    unittest.main()
