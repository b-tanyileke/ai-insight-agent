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
    @patch("pipeline.llm_client.GEMINI_MODEL", "primary")
    @patch("pipeline.llm_client.GEMINI_FALLBACK_MODELS", ["backup-one", "backup-two"])
    def test_quota_failure_tries_backups_in_order(self, post, _sleep):
        """Exhausted models are retried, then the next backup is used."""
        error = requests.HTTPError("quota", response=Mock(status_code=429))
        success = Mock()
        success.json.return_value = {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}
        post.side_effect = [error] * 6 + [success]
        self.assertEqual(call_gemini_raw("system", "prompt"), "ok")
        urls = [call.args[0] for call in post.call_args_list]
        self.assertTrue(all("/primary:" in url for url in urls[:3]))
        self.assertTrue(all("/backup-one:" in url for url in urls[3:6]))
        self.assertIn("/backup-two:", urls[6])

    @patch("pipeline.llm_client.time.sleep")
    @patch("pipeline.llm_client.requests.post")
    @patch("pipeline.llm_client.GEMINI_API_KEY", "test-key")
    @patch("pipeline.llm_client.GEMINI_MODEL", "primary")
    @patch("pipeline.llm_client.GEMINI_FALLBACK_MODELS", ["backup"])
    def test_all_models_fail_and_error_propagates(self, post, _sleep):
        """The caller must still see the final failure after bounded retries."""
        post.side_effect = requests.Timeout("unavailable")
        with self.assertRaises(requests.Timeout):
            call_gemini_raw("system", "prompt")
        self.assertEqual(post.call_count, 6)

    @patch("pipeline.llm_client.requests.post")
    @patch("pipeline.llm_client.GEMINI_API_KEY", "test-key")
    @patch("pipeline.llm_client.GEMINI_MODEL", "primary")
    @patch("pipeline.llm_client.GEMINI_FALLBACK_MODELS", ["backup"])
    def test_permission_failure_does_not_try_backup(self, post):
        """Changing models cannot fix a rejected key or invalid request."""
        post.side_effect = requests.HTTPError("denied", response=Mock(status_code=403))
        with self.assertRaises(requests.HTTPError):
            call_gemini_raw("system", "prompt")
        self.assertEqual(post.call_count, 1)

    @patch("pipeline.llm_client.time.sleep")
    @patch("pipeline.llm_client.requests.post")
    @patch("pipeline.llm_client.GEMINI_API_KEY", "test-key")
    @patch("pipeline.llm_client.GEMINI_MODEL", "primary")
    @patch("pipeline.llm_client.GEMINI_FALLBACK_MODELS", ["primary"])
    def test_duplicate_model_is_not_retried_as_backup(self, post, _sleep):
        """An explicitly repeated primary should not consume extra attempts."""
        post.side_effect = requests.Timeout("unavailable")
        with self.assertRaises(requests.Timeout):
            call_gemini_raw("system", "prompt")
        self.assertEqual(post.call_count, 3)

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
