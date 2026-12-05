import pytest

from doctranslate.pipeline import UsageError, translate_file
from doctranslate.translate.providers import FakeProvider, ProviderError
from tests.helpers.docx_factory import rich_doc
from tests.helpers.pdf_factory import simple_pdf


class Down:
    name = model = "down"

    def translate_batch(self, req):
        raise ProviderError("Gemini API error 402")


def test_translate_file_docx_reports_phases(tmp_path):
    seen = []
    r = translate_file(rich_doc(tmp_path), tmp_path / "o.docx", "en", "ur", FakeProvider,
                       progress=lambda phase, d, t: seen.append(phase))
    assert not r.nothing_translated and r.report.translated == r.report.total > 10
    assert r.qa_path.exists() and r.unit == "paragraphs" and r.output.exists()
    phases = [p for i, p in enumerate(seen) if i == 0 or seen[i - 1] != p]
    assert phases == ["reading", "translating", "writing", "checking"]


def test_translate_file_pdf(tmp_path):
    r = translate_file(simple_pdf(tmp_path), tmp_path / "o.pdf", "en", "fr", FakeProvider)
    assert r.unit == "blocks" and r.report.pdf is not None and r.output.exists()


def test_translate_file_refuses_rtl_pdf_before_building_provider(tmp_path):
    built = []
    with pytest.raises(UsageError, match="arrives in M3"):
        translate_file(simple_pdf(tmp_path), tmp_path / "o.pdf", "en", "ur", lambda t: built.append(t))
    assert built == []


def test_translate_file_nothing_translated(tmp_path):
    r = translate_file(rich_doc(tmp_path), tmp_path / "o.docx", "en", "ur", lambda t: Down())
    assert r.nothing_translated and "402" in r.first_error


def test_cli_usage_error_is_pipeline_usage_error():
    from doctranslate import cli
    assert cli.UsageError is UsageError
