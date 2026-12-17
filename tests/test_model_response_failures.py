"""Verify malformed model output is retryable and does not expose content."""

import unittest
from unittest.mock import Mock, patch

from pipeline.critique import critique_insight
from pipeline.llm_client import ModelResponseError, call_gemini_raw, parse_json_response
from pipeline.synthesize import call_gemini, synthesize_item
from tests.test_synthesis_critique_flow import DRAFT, EVIDENCE, ITEM


class ModelResponseFailureTests(unittest.TestCase):
    """Distinguish processing failures from deliberate rejection decisions."""

    def test_invalid_json_is_reported_without_generated_text(self):
        with self.assertRaises(ModelResponseError) as raised:
            parse_json_response('{"private source text":')
        self.assertNotIn("private source text", str(raised.exception))

    @patch("pipeline.llm_client.GEMINI_API_KEY", "test-key")
    @patch("pipeline.llm_client.requests.post")
    def test_truncated_completion_logs_safe_metadata(self, post):
        response = Mock()
        response.json.return_value = {"modelVersion": "gemini-example", "candidates": [
            {"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": "sensitive text"}]}}
        ]}
        post.return_value = response
        with self.assertLogs("llm_client", level="INFO") as logs:
            with self.assertRaises(ModelResponseError):
                call_gemini_raw("secret instruction", "private article")
        self.assertIn("finish_reason=MAX_TOKENS", str(logs.output))
        self.assertIn("model=gemini-example", str(logs.output))
        self.assertNotIn("sensitive text", str(logs.output))

    @patch("pipeline.synthesize.call_gemini_raw", return_value='{"significant": "false"}')
    def test_writer_rejects_invalid_boolean(self, _call):
        with self.assertRaises(ModelResponseError):
            call_gemini("prompt")

    @patch("pipeline.critique.call_gemini_raw", return_value='{"decision": "approve"}')
    def test_invalid_critic_schema_is_a_processing_error(self, _call):
        from pipeline.client_profiles import load_profile

        with self.assertRaises(ModelResponseError):
            critique_insight(DRAFT, EVIDENCE, load_profile("consulting-firm"))

    @patch("pipeline.synthesize.passes_title_filter", return_value=(True, "test"))
    @patch("pipeline.synthesize.extract_evidence", side_effect=ModelResponseError("invalid JSON"))
    def test_evidence_failure_propagates(self, _evidence, _filter):
        with self.assertRaises(ModelResponseError):
            synthesize_item(ITEM, profile={"id": "example"})

    @patch("pipeline.synthesize.critique_insight", side_effect=ModelResponseError("invalid critic"))
    @patch("pipeline.synthesize.call_gemini", return_value=DRAFT)
    @patch("pipeline.synthesize.extract_evidence", return_value=EVIDENCE)
    @patch("pipeline.synthesize.passes_title_filter", return_value=(True, "test"))
    def test_critic_failure_propagates(self, _filter, _evidence, _writer, _critic):
        from pipeline.client_profiles import load_profile

        with self.assertRaises(ModelResponseError):
            synthesize_item(ITEM, profile=load_profile("consulting-firm"))

    @patch("pipeline.synthesize.call_gemini", return_value={"significant": False})
    @patch("pipeline.synthesize.extract_evidence", return_value=EVIDENCE)
    @patch("pipeline.synthesize.passes_title_filter", return_value=(True, "test"))
    def test_explicit_not_significant_is_a_normal_rejection(self, _filter, _evidence, _writer):
        from pipeline.client_profiles import load_profile

        self.assertIsNone(synthesize_item(ITEM, profile=load_profile("consulting-firm")))


if __name__ == "__main__":
    unittest.main()
