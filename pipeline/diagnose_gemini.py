"""Check Gemini model availability without collecting or publishing articles.

Run with GEMINI_API_KEY set: ``python -m pipeline.diagnose_gemini``. Optionally
set GEMINI_COMPARISON_MODEL to a model available to your API project. This makes
at most one short request per model and can consume quota or incur charges.
"""

import os
import re
import sys
import time

import requests

from pipeline.config import GEMINI_API_KEY, GEMINI_MODEL


MODEL_PATTERN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}$")


def check_model(model, api_key, session=requests):
    """Return safe status metadata; never return response text or credentials."""
    if not MODEL_PATTERN.fullmatch(model):
        raise ValueError("Model must be a simple Gemini model identifier")
    started = time.monotonic()
    try:
        response = session.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
            json={"contents": [{"parts": [{"text": "Reply with OK."}]}]},
            timeout=30,
        )
        result = {"model": model, "http_status": response.status_code,
                  "elapsed_seconds": round(time.monotonic() - started, 2)}
        if response.ok:
            payload = response.json()
            result["resolved_model"] = payload.get("modelVersion")
            # A 200 response with no generated content is not a successful probe.
            result["success"] = bool(payload.get("candidates"))
        else:
            result["success"] = False
            try:
                payload = response.json()
                status = payload.get("error", {}).get("status")
                if isinstance(status, str) and re.fullmatch(r"[A-Z_]{1,50}", status):
                    result["api_status"] = status
            except (ValueError, AttributeError):
                pass
        return result
    except (requests.RequestException, ValueError) as exc:
        return {"model": model, "success": False, "error_type": type(exc).__name__,
                "elapsed_seconds": round(time.monotonic() - started, 2)}


def main():
    """Probe the configured model and optional comparison, without retries."""
    if not GEMINI_API_KEY:
        print("GEMINI_API_KEY is not set; no requests were made.")
        return 1
    models = [GEMINI_MODEL]
    comparison = os.environ.get("GEMINI_COMPARISON_MODEL", "").strip()
    if comparison and comparison != GEMINI_MODEL:
        models.append(comparison)
    if any(not MODEL_PATTERN.fullmatch(model) for model in models):
        print("Invalid model identifier; no requests were made.")
        return 1
    results = [check_model(model, GEMINI_API_KEY) for model in models]
    for result in results:
        print(" ".join(f"{key}={value}" for key, value in result.items()))
    return 0 if all(result["success"] for result in results) else 1


if __name__ == "__main__":
    sys.exit(main())
