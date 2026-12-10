"""Measure current screening against reviewed labels on saved feed items.

Run ``python -m pipeline.evaluate_real_articles`` without network or model calls.
The score measures the previous threshold rule, before weekly capacity and later
filters; a mismatch is reported for review rather than treated as a test error.
"""

import json
from pathlib import Path

from pipeline.client_profiles import load_profile
from pipeline.config import MIN_SCREENING_SCORE
from pipeline.screening import score_item


CASES = Path(__file__).resolve().parent.parent / "data" / "evaluation" / "real_articles.json"


def evaluate_cases(cases, minimum_score=MIN_SCREENING_SCORE):
    """Return per-article decisions and a confusion matrix for each profile."""
    results = []
    for case in cases:
        score, reasons = score_item(case["item"], load_profile(case["profile_id"]))
        selected = score >= minimum_score
        results.append({"case": case, "score": score, "reasons": reasons, "selected": selected})
    return results


def main():
    """Print mismatches and simple profile-level screening metrics."""
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    results = evaluate_cases(cases)
    for profile_id in sorted({case["profile_id"] for case in cases}):
        subset = [result for result in results if result["case"]["profile_id"] == profile_id]
        tp = sum(result["selected"] and result["case"]["relevant"] for result in subset)
        fp = sum(result["selected"] and not result["case"]["relevant"] for result in subset)
        fn = sum(not result["selected"] and result["case"]["relevant"] for result in subset)
        tn = len(subset) - tp - fp - fn
        precision = f"{tp / (tp + fp):.0%}" if tp + fp else "undefined (none selected)"
        recall = f"{tp / (tp + fn):.0%}" if tp + fn else "undefined (no relevant cases)"
        print(f"{profile_id}: TP={tp} FP={fp} FN={fn} TN={tn}; precision={precision}, recall={recall}")
        for result in subset:
            if result["selected"] != result["case"]["relevant"]:
                case = result["case"]
                print(f"  MISMATCH {case['id']}: score={result['score']}; {case['item']['title']}")
    print("Labels were reviewed; this small sample evaluates the legacy threshold, not the live shortlist.")


if __name__ == "__main__":
    main()
