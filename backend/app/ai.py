"""Gemini API adapter for optional AI-assisted seller features."""
import json
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from .config import settings


class AIProviderError(RuntimeError):
    pass


def generate_text(prompt: str, max_output_tokens: int = 900) -> str:
    api_key = getattr(settings, "gemini_api_key", "")
    if not api_key:
        raise AIProviderError("Gemini API key is not configured")
    model = getattr(settings, "gemini_model", "gemini-2.5-flash")
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        + quote(model, safe="") + ":generateContent?key=" + quote(api_key, safe="")
    )
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.6, "maxOutputTokens": max_output_tokens},
    }
    request = Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=25) as response:
            data = json.loads(response.read())
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise AIProviderError("AI provider request failed") from exc
    candidates = data.get("candidates") if isinstance(data, dict) else None
    if not candidates or not isinstance(candidates[0], dict):
        raise AIProviderError("AI provider returned no generated content")
    content = candidates[0].get("content")
    parts = content.get("parts") if isinstance(content, dict) else None
    result = "\n".join(
        part["text"] for part in (parts or [])
        if isinstance(part, dict) and isinstance(part.get("text"), str)
    ).strip()
    if not result:
        raise AIProviderError("AI provider returned empty content")
    return result
