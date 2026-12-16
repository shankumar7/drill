"""Hindi and Hinglish for everything the app shows.

``t("English text", value, ...)`` returns the text in the chosen language, with ``{0}``-style
values filled in. The English text is the key; anything without a translation stays English.
What is saved (database, CSV columns, settings values, rule ids) is always English.
"""

from __future__ import annotations

from backend.i18n_catalog import CATALOG

LANGUAGES = ("English", "Hindi", "Hinglish")
_COLUMN = {"Hindi": 0, "Hinglish": 1}
_language = "English"


def set_language(language: str) -> None:
    global _language
    _language = language if language in LANGUAGES else "English"


def language() -> str:
    return _language


def t_in(lang: str, text: str, *values) -> str:
    column = _COLUMN.get(lang)
    entry = None if column is None else CATALOG.get(text)
    out = entry[column] if entry else text
    return out.format(*values) if values else out


def t(text: str, *values) -> str:
    return t_in(_language, text, *values)
