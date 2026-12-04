import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from google.genai import errors, types

from doctranslate.languages import RTL_CHAR_RE, get_language
from doctranslate.translate.gemini_provider import OUTPUT_SCHEMA, GeminiProvider
from doctranslate.translate.providers import BatchRequest, FakeProvider, ProviderError


def _req(items, system="sys"):
    user = json.dumps({"context": [], "glossary": [], "items": items}, ensure_ascii=False)
    return BatchRequest(system, user, [i["id"] for i in items])


# ---------- FakeProvider ----------

def test_fake_provider_rtl_maps_letters_and_keeps_tags():
    out = FakeProvider(get_language("ur")).translate_batch(
        _req([{"id": "b1", "text": "hi <g1>you</g1> ⟦P0⟧ &amp; <x2/>"}])
    ).translations["b1"]
    assert "<g1>" in out and "</g1>" in out and "⟦P0⟧" in out and "<x2/>" in out and "&amp;" in out
    assert RTL_CHAR_RE.search(out) and "hi" not in out and "you" not in out


def test_fake_provider_ltr_uppercases_text_only():
    out = FakeProvider(get_language("fr")).translate_batch(_req([{"id": "b1", "text": "hi <g1>you</g1>"}]))
    assert out.translations == {"b1": "HI <g1>YOU</g1>"}


def test_fake_provider_fail_ids_are_omitted_and_drop_tags_ids_lose_tags():
    fp = FakeProvider(get_language("ur"), fail_ids={"b1"}, drop_tags_ids={"b2"})
    r = fp.translate_batch(_req([{"id": "b1", "text": "a"}, {"id": "b2", "text": "<g1>b</g1>"}]))
    assert "b1" not in r.translations and "<g1>" not in r.translations["b2"]


def test_fake_provider_error_first_call_then_works_and_records_calls():
    fp = FakeProvider(get_language("ur"), error_first_call=True)
    with pytest.raises(ProviderError):
        fp.translate_batch(_req([{"id": "b1", "text": "a"}]))
    assert "b1" in fp.translate_batch(_req([{"id": "b1", "text": "a"}])).translations
    assert len(fp.calls) == 2


# ---------- GeminiProvider ----------

def _response(text, finish=types.FinishReason.STOP, thoughts=2):
    return SimpleNamespace(
        text=text,
        candidates=[SimpleNamespace(finish_reason=finish)],
        usage_metadata=SimpleNamespace(prompt_token_count=10, candidates_token_count=5, thoughts_token_count=thoughts),
    )


def test_gemini_provider_sends_schema_system_and_parses():
    client = MagicMock()
    client.models.generate_content.return_value = _response('{"translations":[{"id":"b1","text":"سلام"}]}')
    r = GeminiProvider(client=client).translate_batch(BatchRequest("sys", "{}", ["b1"]))
    kw = client.models.generate_content.call_args.kwargs
    assert kw["model"] == "gemini-3.8-flash" and kw["contents"] == "{}"
    cfg = kw["config"]
    assert cfg.system_instruction == "sys" and cfg.response_mime_type == "application/json"
    assert cfg.response_json_schema == OUTPUT_SCHEMA and cfg.max_output_tokens == 16000
    assert cfg.thinking_config.thinking_level == types.ThinkingLevel.LOW
    assert r.translations == {"b1": "سلام"} and r.input_tokens == 10 and r.output_tokens == 7


def test_gemini_provider_keeps_first_of_duplicate_ids_and_tolerates_missing_usage():
    client = MagicMock()
    client.models.generate_content.return_value = _response(
        '{"translations":[{"id":"b1","text":"one"},{"id":"b1","text":"two"}]}', thoughts=None
    )
    r = GeminiProvider(client=client).translate_batch(BatchRequest("sys", "{}", ["b1"]))
    assert r.translations == {"b1": "one"} and r.output_tokens == 5


@pytest.mark.parametrize("finish", [types.FinishReason.MAX_TOKENS, types.FinishReason.SAFETY])
def test_gemini_provider_non_stop_finish_raises_provider_error(finish):
    client = MagicMock()
    client.models.generate_content.return_value = _response('{"translations":[]}', finish=finish)
    with pytest.raises(ProviderError, match="finish"):
        GeminiProvider(client=client).translate_batch(BatchRequest("sys", "{}", ["b1"]))


def test_gemini_provider_invalid_json_raises_provider_error():
    client = MagicMock()
    client.models.generate_content.return_value = _response("not json")
    with pytest.raises(ProviderError):
        GeminiProvider(client=client).translate_batch(BatchRequest("sys", "{}", ["b1"]))


def test_gemini_provider_api_error_raises_provider_error_without_text():
    client = MagicMock()
    client.models.generate_content.side_effect = errors.APIError(429, {"error": {"message": "quota SECRET-DOC"}})
    with pytest.raises(ProviderError) as ei:
        GeminiProvider(client=client).translate_batch(BatchRequest("sys", "SECRET-DOC", ["b1"]))
    assert "429" in str(ei.value) and "SECRET-DOC" not in str(ei.value)


def test_gemini_provider_default_client_retries_and_times_out(monkeypatch):
    import doctranslate.translate.gemini_provider as gp

    seen = {}
    monkeypatch.setattr(gp.genai, "Client", lambda **kw: seen.update(kw) or MagicMock())
    GeminiProvider().client
    opts = seen["http_options"]
    assert opts.timeout and opts.timeout >= 60_000
    assert opts.retry_options.attempts >= 4 and 429 in opts.retry_options.http_status_codes


def test_gemini_client_is_created_once_across_threads(monkeypatch):
    # the engine calls the provider from several threads; a second Client replaced the first, which was then
    # garbage-collected and closed while a request was still using it ("the client has been closed")
    import threading

    from doctranslate.translate import gemini_provider as gp

    made = []

    class SlowClient:
        def __init__(self, **kw):
            threading.Event().wait(0.05)  # time.sleep is patched out in conftest
            made.append(self)

    monkeypatch.setattr(gp.genai, "Client", SlowClient)
    p = gp.GeminiProvider()
    got = []
    threads = [threading.Thread(target=lambda: got.append(p.client)) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(made) == 1 and all(c is made[0] for c in got)
