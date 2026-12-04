import pytest

from doctranslate.inline import Atom, TagError, Text, check_tags, parse, plain_text, serialize


def test_roundtrip_with_groups_atoms_and_escaping():
    chunks = [Text("a < b & ", None), Text("bold", 1), Atom(2), Text(" end", None)]
    s = serialize(chunks)
    assert s == "a &lt; b &amp; <g1>bold</g1><x2/> end"
    assert parse(s) == chunks


@pytest.mark.parametrize("bad", ["<g1><g2>x</g2></g1>", "<g1>x", "x</g1>", "<q>x</q>", "<g1>x</g2>"])
def test_parse_rejects_nested_or_unbalanced(bad):
    with pytest.raises(TagError):
        parse(bad)


def test_check_tags_accepts_reordered_and_split_groups():
    assert check_tags("<g1>a</g1> b <x2/>", "b <x2/> <g1>a</g1> <g1>c</g1>") == []


def test_check_tags_reports_missing_unknown_and_duplicate_atoms():
    errs = check_tags("<g1>a</g1><x2/>", "<g3>a</g3><x2/><x2/>")
    assert any("g1" in e for e in errs)
    assert any("g3" in e for e in errs)
    assert any("x2" in e for e in errs)


def test_check_tags_reports_unparseable_target():
    errs = check_tags("<g1>a</g1>", "<g1>a")
    assert errs and "parse" in errs[0]


def test_plain_text_strips_tags_and_unescapes():
    assert plain_text("a &lt; <g1>b</g1><x1/>") == "a < b"
