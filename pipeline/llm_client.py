"""Shared low-level Gemini API calling logic, used by synthesize.py and title_filter.py."""

import json
import logging
import re
import time

import requests

from pipeline.config import GEMINI_API_KEY, GEMINI_FALLBACK_MODELS, GEMINI_MODEL

logger = logging.getLogger("llm_client")


class ModelResponseError(ValueError):
    """A model response could not be safely processed and may be retried later."""


def call_gemini_raw(system_instruction, user_prompt, temperature=0.2, timeout=30):
    """Calls Gemini and returns the raw text response. Raises on failure --
    callers decide how to handle errors (retry, skip, default, etc.)."""
    if not GEMINI_API_KEY:
        raise RuntimeError(
            "GEMINI_API_KEY not set. Run: export GEMINI_API_KEY=\"your-key-here\""
        )

    body = {
        "system_instruction": {"parts": [{"text": system_instruction}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": {"temperature": temperature},
    }
    # Deduplicate configured IDs, including a primary also listed as a backup.
    models = list(dict.fromkeys([GEMINI_MODEL, *GEMINI_FALLBACK_MODELS]))
    for index, model in enumerate(models):
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}", model):
            raise ValueError("Invalid Gemini model identifier")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        succeeded = False
        for attempt in range(3):
            try:
                resp = requests.post(
                    url,
                    headers={"Content-Type": "application/json", "x-goog-api-key": GEMINI_API_KEY},
                    json=body,
                    timeout=timeout,
                )
                resp.raise_for_status()
                succeeded = True
                break
            except requests.RequestException as exc:
                response = getattr(exc, "response", None)
                retryable = isinstance(exc, (requests.Timeout, requests.ConnectionError)) or (
                    response is not None and response.status_code in {429, 500, 502, 503, 504}
                )
                if not retryable:
                    raise
                if attempt == 2:
                    if index == len(models) - 1:
                        raise
                    logger.warning("Gemini model %s unavailable after retries; trying next model", model)
                    break
                delay = 2 ** attempt
                logger.warning("Temporary Gemini request failure for %s; retrying in %d seconds", model, delay)
                time.sleep(delay)
        # A successful HTTP response ends the outer loop; an exhausted model
        # falls through to the next one without hiding the final failure.
        if succeeded:
            logger.info("Gemini request succeeded using configured model=%s", model)
            break
    try:
        data = resp.json()
        candidate = data["candidates"][0]
        model = data.get("modelVersion")
        finish = candidate.get("finishReason")
        # Only log simple metadata, never provider text, prompts, or secrets.
        safe_model = model if isinstance(model, str) and re.fullmatch(r"[\w.:-]{1,100}", model) else "unknown"
        safe_finish = finish if isinstance(finish, str) and re.fullmatch(r"[A-Z_]{1,50}", finish) else "unknown"
        logger.info("Gemini response: model=%s finish_reason=%s", safe_model, safe_finish)
        if finish is not None and finish != "STOP":
            raise ModelResponseError(f"Gemini response did not complete normally: {safe_finish}")
        text = candidate["content"]["parts"][0]["text"]
        if not isinstance(text, str) or not text.strip():
            raise ModelResponseError("Gemini response contains no text")
        return text
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        if isinstance(exc, ModelResponseError):
            raise
        raise ModelResponseError("Gemini response was missing usable content") from exc


def parse_json_response(text):
    """Strips accidental markdown fences and parses JSON."""
    try:
        text = text.strip()
        if text.startswith("```"):
            parts = text.split("```")
            if len(parts) < 3:
                raise ModelResponseError("Model returned an incomplete JSON fence")
            text = parts[1]
            if text.startswith("json"):
                text = text[4:]
        return json.loads(text.strip())
    except (json.JSONDecodeError, AttributeError, TypeError) as exc:
        raise ModelResponseError("Model returned invalid JSON") from exc
