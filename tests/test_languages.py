import pytest

from doctranslate.languages import RTL_CHAR_RE, UnknownLanguageError, get_language


def test_urdu_is_rtl_with_cs_font():
    ur = get_language("ur")
    assert ur.rtl and ur.docx_cs_font and ur.docx_lang == "ur-PK"


def test_english_is_ltr():
    assert get_language("en").rtl is False


def test_unknown_language_raises():
    with pytest.raises(UnknownLanguageError):
        get_language("xx")


def test_rtl_char_re_detects_urdu_not_latin():
    assert RTL_CHAR_RE.search("یہ") and not RTL_CHAR_RE.search("abc 123")
