"""Google Gemini provider (google-genai SDK). Reads GEMINI_API_KEY from the environment."""

from __future__ import annotations

import json
import threading

import httpx2
from google import genai
from google.genai import errors, types

from doctranslate.translate.providers import BatchRequest, BatchResult, ProviderError

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "translations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "string"}, "text": {"type": "string"}},
                "required": ["id", "text"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["translations"],
    "additionalProperties": False,
}


REQUEST_TIMEOUT_MS = 180_000  # one batch; thinking models can be slow


class GeminiProvider:
    name = "gemini"

    def __init__(self, model: str = "gemini-3.8-flash", thinking_level: str = "low", client=None):
        self.model = model
        self.thinking_level = thinking_level
        self._client = client
        self._lock = threading.Lock()

    @property
    def client(self):
        # one client for all engine threads: a replaced client is garbage-collected and closes its connection
        # under a request still using it ("Cannot send a request, as the client has been closed")
        with self._lock:
            if self._client is None:
                self._client = genai.Client(http_options=types.HttpOptions(
                    timeout=REQUEST_TIMEOUT_MS,
                    retry_options=types.HttpRetryOptions(
                        attempts=5, initial_delay=2.0, max_delay=60.0,
                        http_status_codes=[408, 429, 500, 502, 503, 504],
                    ),
                ))
            return self._client

    def translate_batch(self, req: BatchRequest) -> BatchResult:
        config = types.GenerateContentConfig(
            system_instruction=req.system,
            response_mime_type="application/json",
            response_json_schema=OUTPUT_SCHEMA,
            max_output_tokens=16000,
            thinking_config=types.ThinkingConfig(thinking_level=self.thinking_level),
        )
        try:
            resp = self.client.models.generate_content(model=self.model, contents=req.user, config=config)
        except errors.APIError as e:
            raise ProviderError(f"Gemini API error {e.code}") from None
        except (httpx2.HTTPError, OSError) as e:
            raise ProviderError(f"Gemini connection error ({type(e).__name__})") from None

        finish = resp.candidates[0].finish_reason if resp.candidates else None
        if finish != types.FinishReason.STOP:
            raise ProviderError(f"Gemini finish_reason {finish}")
        try:
            items = json.loads(resp.text)["translations"]
            translations: dict[str, str] = {}
            for it in items:
                translations.setdefault(str(it["id"]), str(it["text"]))
        except (json.JSONDecodeError, KeyError, TypeError) as e:
            raise ProviderError(f"Gemini returned invalid JSON ({type(e).__name__})") from None

        u = resp.usage_metadata
        return BatchResult(
            translations,
            input_tokens=(u.prompt_token_count or 0) if u else 0,
            output_tokens=((u.candidates_token_count or 0) + (u.thoughts_token_count or 0)) if u else 0,
        )
