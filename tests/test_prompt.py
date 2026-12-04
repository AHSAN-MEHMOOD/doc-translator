import json

from doctranslate.glossary import GlossaryEntry
from doctranslate.languages import get_language
from doctranslate.profiles import load_profile
from doctranslate.translate.prompt import build_system_prompt, build_user_payload


def test_system_prompt_names_languages_and_tag_rules():
    s = build_system_prompt(load_profile("legal"), get_language("en"), get_language("ur"))
    assert "English" in s and "Urdu" in s and "<g" in s and "<x" in s and "⟦P" in s
    assert load_profile("legal").instructions.strip() in s


def test_user_payload_is_json_with_items_context_and_glossary():
    d = json.loads(build_user_payload([("b1", "Hello")], ["prev"], [GlossaryEntry("Fee", "فیس")]))
    assert d["items"] == [{"id": "b1", "text": "Hello"}]
    assert d["context"] == ["prev"]
    assert d["glossary"] == [{"source": "Fee", "target": "فیس"}]


def test_user_payload_keeps_non_ascii_readable():
    assert "فیس" in build_user_payload([("b1", "فیس")], [], [])
