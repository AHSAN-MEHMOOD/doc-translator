import json

from doctranslate.glossary import Glossary, GlossaryEntry
from doctranslate.inline import check_tags
from doctranslate.languages import RTL_CHAR_RE, get_language
from doctranslate.model import Block, BlockKind, BlockStatus, Document
from doctranslate.profiles import load_profile
from doctranslate.translate.cache import TranslationCache, make_key
from doctranslate.translate.engine import EngineConfig, TranslationEngine
from doctranslate.translate.providers import FakeProvider

UR = get_language("ur")
EN = get_language("en")


def _doc(*sources):
    return Document("docx", "en", "ur", [Block(f"b{i}", BlockKind.PARAGRAPH, s) for i, s in enumerate(sources)])


def _engine(provider, **kw):
    cfg = kw.pop("config", EngineConfig())
    return TranslationEngine(provider, load_profile("general"), EN, UR, config=cfg, **kw)


def _sent_ids(provider):
    return [item["id"] for req in provider.calls for item in json.loads(req.user)["items"]]


def test_cache_roundtrip_and_key_depends_on_every_part():
    c = TranslationCache(":memory:")
    assert c.get("k") is None
    c.put("k", "v")
    assert c.get("k") == "v"
    base = ("m", "en", "ur", "general", "fp", "text")
    keys = {make_key(*base)} | {make_key(*base[:i], "X", *base[i + 1:]) for i in range(len(base))}
    assert len(keys) == len(base) + 1


def test_engine_translates_all_blocks_and_keeps_tags():
    doc = _doc("Hello <g1>world</g1>", "Second<x1/> line", "Third")
    stats = _engine(FakeProvider(UR)).translate_document(doc)
    assert [b.status for b in doc.blocks] == [BlockStatus.TRANSLATED] * 3
    for b in doc.blocks:
        assert check_tags(b.source, b.target) == [] and RTL_CHAR_RE.search(b.target)
    assert stats.translated == 3 and stats.failed == 0


def test_engine_skips_blocks_without_letters():
    fp = FakeProvider(UR)
    doc = _doc("", "  ", "1.", "—", "12", "<x1/>", "https://example.org", "Real text")
    stats = _engine(fp).translate_document(doc)
    for b in doc.blocks[:7]:
        assert b.status == BlockStatus.SKIPPED and b.target == b.source
    assert doc.blocks[7].status == BlockStatus.TRANSLATED
    assert _sent_ids(fp) == ["b7"] and stats.skipped == 7


def test_engine_retries_then_marks_failed_keeping_source():
    fp = FakeProvider(UR, fail_ids={"b1"})
    doc = _doc("one", "two", "three")
    stats = _engine(fp).translate_document(doc)
    b1 = doc.blocks[1]
    assert b1.status == BlockStatus.FAILED and b1.target == b1.source and b1.error
    assert doc.blocks[0].status == doc.blocks[2].status == BlockStatus.TRANSLATED
    assert stats.failed == 1 and stats.translated == 2
    assert _sent_ids(fp).count("b1") == 3  # first try + 2 retries


def test_engine_rejects_dropped_tags_as_failed():
    doc = _doc("Hello <g1>world</g1>")
    _engine(FakeProvider(UR, drop_tags_ids={"b0"})).translate_document(doc)
    assert doc.blocks[0].status == BlockStatus.FAILED and "g1" in doc.blocks[0].error


def test_engine_restores_protected_tokens_and_dnt_terms():
    fp = FakeProvider(UR)
    doc = _doc("Visit https://example.org/a?x=1&amp;y=2 or Acme now")
    _engine(fp, glossary=Glossary([GlossaryEntry("Acme", None)])).translate_document(doc)
    t = doc.blocks[0].target
    assert "https://example.org/a?x=1&amp;y=2" in t and "Acme" in t and "⟦P" not in t
    sent = json.loads(fp.calls[0].user)["items"][0]["text"]
    assert "example.org" not in sent and "Acme" not in sent


def test_engine_sends_matching_glossary_entries_and_context():
    fp = FakeProvider(UR)
    g = Glossary([GlossaryEntry("Fee", "فیس"), GlossaryEntry("Unused", "x")])
    doc = _doc("Intro text", "The Fee is due")
    _engine(fp, glossary=g, config=EngineConfig(batch_size=1)).translate_document(doc)
    payload = json.loads(fp.calls[1].user)
    assert payload["glossary"] == [{"source": "Fee", "target": "فیس"}]
    assert payload["context"] == ["Intro text"]


def test_engine_dedups_identical_sources_and_uses_cache():
    cache = TranslationCache(":memory:")
    fp = FakeProvider(UR)
    doc = _doc("Same text", "Same text")
    _engine(fp, cache=cache).translate_document(doc)
    assert _sent_ids(fp) == ["b0"] and doc.blocks[1].target == doc.blocks[0].target

    fp2 = FakeProvider(UR)
    doc2 = _doc("Same text", "Same text")
    stats = _engine(fp2, cache=cache).translate_document(doc2)
    assert fp2.calls == [] and stats.cached == 2 and stats.translated == 2
    assert doc2.blocks[0].status == BlockStatus.TRANSLATED


def test_engine_batches_by_batch_size():
    fp = FakeProvider(UR)
    doc = _doc(*[f"text number {chr(97 + i % 26)}{i}" for i in range(65)])
    _engine(fp, config=EngineConfig(batch_size=30)).translate_document(doc)
    assert sorted(len(json.loads(r.user)["items"]) for r in fp.calls) == [5, 30, 30]


def test_engine_provider_error_on_batch_retries_smaller_batches():
    fp = FakeProvider(UR, error_first_call=True)
    doc = _doc("one", "two", "three", "four")
    stats = _engine(fp, config=EngineConfig(batch_size=4, workers=1)).translate_document(doc)
    assert stats.translated == 4 and stats.failed == 0
    assert [len(json.loads(r.user)["items"]) for r in fp.calls] == [4, 2, 2]


def test_engine_reports_progress_and_tokens():
    seen = []
    doc = _doc("one", "two")
    _engine(FakeProvider(UR)).translate_document(doc, progress=lambda d, t: seen.append((d, t)))
    assert seen and seen[-1][0] == seen[-1][1]


class _Canned:
    """Provider that answers every item with a fixed translation."""
    name = model = "canned"

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def translate_batch(self, req):
        from doctranslate.translate.providers import BatchResult

        self.calls.append(req)
        ids = [item["id"] for item in json.loads(req.user)["items"]]
        return BatchResult({i: self.answers[i] for i in ids if i in self.answers})


def test_engine_rejects_translation_that_drops_all_text():
    doc = _doc("See the attached note<x1/>", "Total <g1>amount</g1> due now")
    stats = _engine(_Canned({"b0": "<x1/>", "b1": "<g1>  </g1>"})).translate_document(doc)
    for b in doc.blocks:
        assert b.status == BlockStatus.FAILED and b.target == b.source and "no text" in b.error
    assert stats.failed == 2


def test_engine_rejects_xml_illegal_characters_and_does_not_cache_them():
    cache = TranslationCache(":memory:")
    doc = _doc("Hello world")
    _engine(_Canned({"b0": "سلام\x0bدنیا"}), cache=cache).translate_document(doc)
    assert doc.blocks[0].status == BlockStatus.FAILED and "control character" in doc.blocks[0].error
    doc2 = _doc("Hello world")
    _engine(FakeProvider(UR), cache=cache).translate_document(doc2)
    assert doc2.blocks[0].status == BlockStatus.TRANSLATED and "\x0b" not in doc2.blocks[0].target


def test_engine_waits_between_retry_rounds_after_provider_errors(monkeypatch):
    import doctranslate.translate.engine as eng

    slept = []
    monkeypatch.setattr(eng.time, "sleep", slept.append)
    fp = FakeProvider(UR, error_first_call=True)
    _engine(fp, config=EngineConfig(retry_delay=1.5)).translate_document(_doc("one"))
    assert slept == [1.5]


def test_engine_leaves_prefailed_blocks_untouched():
    fp = FakeProvider(UR)
    doc = _doc("readable text", "garbled text")
    bad = doc.blocks[1]
    bad.status, bad.error, bad.target = BlockStatus.FAILED, "unreadable source text", bad.source
    stats = _engine(fp).translate_document(doc)
    assert bad.status == BlockStatus.FAILED and bad.error == "unreadable source text" and bad.target == bad.source
    assert _sent_ids(fp) == ["b0"] and stats.translated == 1


def test_engine_rejects_malformed_tags_in_a_reply_instead_of_crashing():
    # a model reply with nested group tags aborted a whole 26-page PDF run (wiki-en-lahore)
    doc = _doc("Total <g1>amount</g1> due <g2>now</g2>", "Hello world")
    stats = _engine(_Canned({"b0": "<g1>montant <g2>total</g2></g1> dû", "b1": "سلام دنیا"})).translate_document(doc)
    assert doc.blocks[0].status == BlockStatus.FAILED and "tag" in doc.blocks[0].error
    assert doc.blocks[1].status == BlockStatus.TRANSLATED and stats.failed == 1
