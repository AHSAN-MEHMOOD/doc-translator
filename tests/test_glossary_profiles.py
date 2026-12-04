import pytest

from doctranslate.glossary import Glossary, GlossaryEntry, load_glossary
from doctranslate.profiles import UnknownProfileError, load_profile


def test_glossary_csv_dnt_and_lookup(tmp_path):
    p = tmp_path / "g.csv"
    p.write_text("source,target\nLicensor,لائسنس دہندہ\nAcme,\n", encoding="utf-8")
    g = load_glossary(p)
    assert g.dnt_terms() == ["Acme"]
    assert [e.source for e in g.for_text("the licensor shall")] == ["Licensor"]


def test_glossary_accepts_utf8_bom_and_skips_blank_rows(tmp_path):
    p = tmp_path / "g.csv"
    p.write_text("﻿source,target\n\nFee,فیس\n", encoding="utf-8")
    assert load_glossary(p).entries == [GlossaryEntry("Fee", "فیس")]


def test_glossary_rejects_missing_header(tmp_path):
    p = tmp_path / "g.csv"
    p.write_text("a,b\nx,y\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_glossary(p)


def test_glossary_fingerprint_changes_with_content():
    a = Glossary([GlossaryEntry("Fee", "فیس")])
    b = Glossary([GlossaryEntry("Fee", "معاوضہ")])
    assert a.fingerprint() != b.fingerprint() and a.fingerprint() == Glossary(list(a.entries)).fingerprint()


def test_all_four_profiles_load():
    for name in ["general", "legal", "ngo", "academic"]:
        assert load_profile(name).instructions.strip()


def test_unknown_profile_raises():
    with pytest.raises(UnknownProfileError):
        load_profile("poetry")
