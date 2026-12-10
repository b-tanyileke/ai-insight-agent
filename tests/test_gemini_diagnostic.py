"""Tests for safe, non-publishing Gemini diagnostic requests."""

import unittest
from unittest.mock import Mock, patch

import requests

from pipeline.diagnose_gemini import check_model


class GeminiDiagnosticTests(unittest.TestCase):
    """Responses report status without exposing keys or provider text."""

    def test_success_reports_resolved_model(self):
        session = Mock()
        session.post.return_value = Mock(ok=True, status_code=200)
        session.post.return_value.json.return_value = {"modelVersion": "gemini-example", "candidates": [{}]}
        result = check_model("gemini-flash-latest", "private-key", session)
        self.assertTrue(result["success"])
        self.assertEqual(result["resolved_model"], "gemini-example")
        self.assertNotIn("private-key", str(result))

    def test_503_reports_status_but_not_response_message(self):
        session = Mock()
        session.post.return_value = Mock(ok=False, status_code=503)
        session.post.return_value.json.return_value = {"error": {"status": "UNAVAILABLE", "message": "sensitive details"}}
        result = check_model("gemini-flash-latest", "private-key", session)
        self.assertEqual(result["api_status"], "UNAVAILABLE")
        self.assertFalse(result["success"])
        self.assertNotIn("sensitive details", str(result))

    def test_timeout_is_reported_without_exception_details(self):
        session = Mock()
        session.post.side_effect = requests.Timeout("private-key")
        result = check_model("gemini-flash-latest", "private-key", session)
        self.assertEqual(result["error_type"], "Timeout")
        self.assertNotIn("private-key", str(result))

    def test_invalid_model_never_makes_request(self):
        session = Mock()
        with self.assertRaises(ValueError):
            check_model("../unexpected", "private-key", session)
        session.post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
