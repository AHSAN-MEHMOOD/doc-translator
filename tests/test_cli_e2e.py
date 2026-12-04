import json
import os

import docx
from docx.oxml.ns import qn

from doctranslate.cli import load_dotenv, main
from tests.helpers.docx_factory import rich_doc


def _run(args):
    return main(["translate", *args, "--provider", "fake", "--cache", ":memory:"])


def test_cli_translates_docx_end_to_end_with_fake_provider(tmp_path):
    src = rich_doc(tmp_path)
    out = tmp_path / "out.docx"
    assert _run([str(src), "-o", str(out), "--source", "en", "--target", "ur"]) == 0
    report = json.loads((tmp_path / "out.docx.qa.json").read_text(encoding="utf-8"))
    assert report["failed"] == 0 and report["translated"] == report["total"] > 10
    d = docx.Document(out)
    assert len(d.tables) == 1 and len(d.tables[0].rows) == 2
    assert d.paragraphs[0]._p.pPr.find(qn("w:bidi")) is not None
    assert "Intro" not in d.paragraphs[0].text


def test_cli_default_output_name(tmp_path):
    src = rich_doc(tmp_path)
    assert _run([str(src), "--source", "en", "--target", "ar"]) == 0
    assert (tmp_path / "rich.ar.docx").exists() and (tmp_path / "rich.ar.docx.qa.json").exists()


def test_cli_rejects_pdf_with_clear_message(tmp_path, capsys):
    pdf = tmp_path / "x.pdf"
    pdf.write_bytes(b"%PDF-1.7")
    assert _run([str(pdf), "--source", "en", "--target", "ur"]) == 2
    assert "PDF support arrives in milestone M2" in capsys.readouterr().err


def test_cli_usage_errors_exit_code_2(tmp_path, capsys):
    src = rich_doc(tmp_path)
    assert _run([str(src), "--source", "en", "--target", "xx"]) == 2
    assert _run([str(src), "--source", "en", "--target", "ur", "--profile", "poetry"]) == 2
    assert _run([str(tmp_path / "missing.docx"), "--source", "en", "--target", "ur"]) == 2
    err = capsys.readouterr().err
    assert "unknown language" in err and "unknown profile" in err and "not found" in err


def test_cli_gemini_without_key_exits_2(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)  # no .env here
    src = rich_doc(tmp_path)
    assert main(["translate", str(src), "--source", "en", "--target", "ur", "--cache", ":memory:"]) == 2
    assert "GEMINI_API_KEY" in capsys.readouterr().err


def test_load_dotenv_sets_missing_vars_only(tmp_path, monkeypatch):
    monkeypatch.delenv("DT_TEST_A", raising=False)
    monkeypatch.setenv("DT_TEST_B", "existing")
    env = tmp_path / ".env"
    env.write_text('# comment\nDT_TEST_A="from file"\nDT_TEST_B=from file\nEMPTY=\n', encoding="utf-8")
    load_dotenv(env)
    assert os.environ["DT_TEST_A"] == "from file" and os.environ["DT_TEST_B"] == "existing"
    assert "EMPTY" not in os.environ


def test_cli_exits_3_when_nothing_could_be_translated(tmp_path, capsys, monkeypatch):
    import doctranslate.cli as cli
    from doctranslate.translate.providers import ProviderError

    class Down:
        name = model = "down"

        def translate_batch(self, req):
            raise ProviderError("Gemini API error 429")

    monkeypatch.setattr(cli, "_provider", lambda args, tgt: Down())
    src = rich_doc(tmp_path)
    assert _run([str(src), "-o", str(tmp_path / "o.docx"), "--source", "en", "--target", "ur"]) == 3
    err = capsys.readouterr().err
    assert "no paragraph could be translated" in err and "429" in err
    assert (tmp_path / "o.docx.qa.json").exists()
