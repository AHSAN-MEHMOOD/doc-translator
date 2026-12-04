import json

from doctranslate.languages import get_language
from doctranslate.model import Block, BlockKind, BlockStatus, Document
from doctranslate.qa import build_report
from doctranslate.translate.engine import EngineStats


def _b(id, source, target, status, error=None):
    return Block(id, BlockKind.PARAGRAPH, source, target=target, status=status, error=error)


def test_qa_flags_failed_unchanged_and_missing_script():
    doc = Document("docx", "en", "ur", [
        _b("b0", "Hello", "Hello", BlockStatus.FAILED, error="missing g1"),
        _b("b1", "Keep me", "Keep me", BlockStatus.TRANSLATED),
        _b("b2", "Good day", "Bon jour", BlockStatus.TRANSLATED),
        _b("b3", "Fine", "ٹھیک", BlockStatus.TRANSLATED),
        _b("b4", "12", "12", BlockStatus.SKIPPED),
    ])
    stats = EngineStats(translated=3, skipped=1, failed=1, input_tokens=10, output_tokens=20)
    r = build_report(doc, stats, get_language("ur"), ["tracked changes present"])
    types = {(i["block_id"], i["type"]) for i in r.issues}
    assert types == {("b0", "failed"), ("b1", "unchanged"), ("b2", "no_target_script")}
    assert next(i for i in r.issues if i["type"] == "failed")["detail"] == "missing g1"
    assert (r.total, r.translated, r.skipped, r.failed) == (5, 3, 1, 1)
    data = json.loads(r.to_json())
    assert data["warnings"] == ["tracked changes present"] and data["input_tokens"] == 10
    assert data["issues"][0]["kind"] == "paragraph" and "preview" in data["issues"][0]


def test_qa_ltr_target_flags_leftover_rtl_script():
    doc = Document("docx", "ur", "en", [_b("b0", "یہ جملہ", "یہ sentence", BlockStatus.TRANSLATED)])
    r = build_report(doc, EngineStats(translated=1), get_language("en"), [])
    assert [i["type"] for i in r.issues] == ["no_target_script"]


def test_qa_flags_translation_without_text_and_missing_glossary_term():
    from doctranslate.glossary import Glossary, GlossaryEntry

    doc = Document("docx", "en", "ur", [
        _b("b0", "See note<x1/>", "<x1/>", BlockStatus.TRANSLATED),
        _b("b1", "The Licensee shall pay", "صارف ادا کرے گا", BlockStatus.TRANSLATED),
        _b("b2", "The Licensee agrees", "لائسنس یافتہ متفق ہے", BlockStatus.TRANSLATED),
    ])
    gl = Glossary([GlossaryEntry("Licensee", "لائسنس یافتہ")])
    r = build_report(doc, EngineStats(translated=3), get_language("ur"), [], glossary=gl)
    assert {(i["block_id"], i["type"]) for i in r.issues} == {("b0", "empty_translation"), ("b1", "glossary_term_missing")}
    assert "لائسنس یافتہ" in next(i for i in r.issues if i["type"] == "glossary_term_missing")["detail"]
