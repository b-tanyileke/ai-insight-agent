"""Compare live shadow-model scores with reviewed real-article labels.

Run explicitly with ``python -m pipeline.evaluate_shadow``. This sends the
saved examples to Gemini in one batch per profile and may incur API charges.
"""

import json

from pipeline.client_profiles import load_profile
from pipeline.evaluate_real_articles import CASES
from pipeline.ranking_shadow import review_candidates


def main():
    """Print scores alongside human labels; no selection threshold is assumed."""
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    for profile_id in sorted({case["profile_id"] for case in cases}):
        subset = [case for case in cases if case["profile_id"] == profile_id]
        results = review_candidates([case["item"] for case in subset], load_profile(profile_id))
        print(f"\n{profile_id}:")
        for result in sorted(results, key=lambda entry: entry["id"]):
            case = subset[result["id"]]
            print(f"  {case['id']}: human_relevant={case['relevant']} "
                  f"model_score={result['relevance']}/3; {result['reason']}")


if __name__ == "__main__":
    main()
