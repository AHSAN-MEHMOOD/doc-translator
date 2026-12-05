"""Supported languages, their text direction and Word font settings."""

from __future__ import annotations

import re
from dataclasses import dataclass

# Strong right-to-left code points: Hebrew, Arabic (incl. Urdu/Persian extensions), presentation forms.
RTL_CHAR_RE = re.compile("[֐-ࣿיִ-﷿ﹰ-﻿]")


class UnknownLanguageError(ValueError):
    pass


@dataclass(frozen=True)
class Language:
    code: str
    name: str
    rtl: bool
    docx_cs_font: str | None  # complex-script font written to w:rFonts/@w:cs
    docx_lang: str  # BCP-47 tag written to w:lang


_LANGUAGES = {
    lang.code: lang
    for lang in [
        Language("en", "English", False, None, "en-US"),
        Language("ur", "Urdu", True, "Noto Nastaliq Urdu", "ur-PK"),
        Language("ar", "Arabic", True, "Noto Naskh Arabic", "ar-SA"),
        Language("fa", "Persian", True, "Noto Naskh Arabic", "fa-IR"),
        Language("ps", "Pashto", True, "Noto Naskh Arabic", "ps-AF"),
        Language("sd", "Sindhi", True, "Noto Naskh Arabic", "sd-Arab-PK"),
        Language("he", "Hebrew", True, "Noto Sans Hebrew", "he-IL"),
        Language("fr", "French", False, None, "fr-FR"),
        Language("de", "German", False, None, "de-DE"),
        Language("es", "Spanish", False, None, "es-ES"),
        Language("tr", "Turkish", False, None, "tr-TR"),
        Language("zh", "Chinese", False, None, "zh-CN"),
        Language("hi", "Hindi", False, None, "hi-IN"),
    ]
}


def all_languages() -> list[Language]:
    """Every supported language, in the order above (English first)."""
    return list(_LANGUAGES.values())


def get_language(code: str) -> Language:
    try:
        return _LANGUAGES[code.lower()]
    except KeyError:
        raise UnknownLanguageError(
            f"unknown language code {code!r}; supported: {', '.join(sorted(_LANGUAGES))}"
        ) from None
