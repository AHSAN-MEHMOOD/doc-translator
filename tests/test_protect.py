from doctranslate.protect import mask, missing_tokens, unmask


def test_mask_url_email_and_dnt_only_outside_tags():
    src = "Visit <g1>https://x.org</g1> or a@b.com, Acme Ltd agrees."
    m = mask(src, ["Acme Ltd"])
    assert "https://x.org" not in m.text and "a@b.com" not in m.text and "Acme Ltd" not in m.text
    assert "<g1>" in m.text and "</g1>" in m.text and len(m.tokens) == 3
    assert unmask(m.text, m.tokens) == src


def test_mask_keeps_trailing_sentence_punctuation_out_of_url():
    m = mask("See https://x.org/a.", [])
    assert m.text == "See ⟦P0⟧." and m.tokens == {"⟦P0⟧": "https://x.org/a"}


def test_mask_dnt_is_whole_word_and_case_sensitive():
    m = mask("Acme and Acmeville and acme", ["Acme"])
    assert m.text == "⟦P0⟧ and Acmeville and acme"


def test_mask_prefers_longest_dnt_term():
    m = mask("Acme Software Ltd signs", ["Acme", "Acme Software Ltd"])
    assert m.tokens == {"⟦P0⟧": "Acme Software Ltd"}


def test_mask_without_protected_content_is_identity():
    m = mask("plain <g1>text</g1> &amp; more", [])
    assert m.text == "plain <g1>text</g1> &amp; more" and m.tokens == {}


def test_missing_tokens_detects_dropped_token():
    m = mask("see https://x.org", [])
    assert missing_tokens("دیکھیں", m.tokens) == ["⟦P0⟧"]
    assert missing_tokens("دیکھیں ⟦P0⟧", m.tokens) == []
