"""Verify real-article evaluation reports threshold decisions without APIs."""

import unittest

from pipeline.evaluate_real_articles import evaluate_cases


class RealArticleEvaluationTests(unittest.TestCase):
    """Relevant articles missed by screening must remain visible as mismatches."""

    def test_relevant_article_with_no_keyword_is_not_silently_counted_as_selected(self):
        # This case exercises the actual screening function and profile, rather
        # than mocking the current decision we want to investigate.
        case = {
            "id": "example",
            "profile_id": "consulting-firm",
            "item": {"title": "AI assistant handles project work", "summary": "", "business_priority": "high"},
            "relevant": True,
        }
        result = evaluate_cases([case])[0]
        self.assertEqual(result["score"], 3)
        self.assertFalse(result["selected"])


if __name__ == "__main__":
    unittest.main()
