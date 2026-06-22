"""Wording: every text the app shows goes through tr(), so the admin can translate it.

The app is written in English. On the Wording page the admin adds languages and types
a translation for any text; a text without one is shown in English. English itself can
be reworded the same way, which is how the app's name is changed. Each person picks
their language on their account page; the admin sets the one used until they do, which
is also the language of the login screen.

    tr("Save changes")                      a plain text
    tr("Saved: {0} added", len(added))      a text with values filled in

A translation keeps the {0}, {1} marks of its English text, in any order. One whose
marks are broken is ignored, so a typing mistake cannot take a page down.
"""

from __future__ import annotations

import ast
import re
from functools import lru_cache
from pathlib import Path

ENGLISH = "English"
LANGUAGE_KEY = "language"
_STATE = "wording"  # st.session_state: (language, {english: translation}) for this run
_ROOT = Path(__file__).parent


# ---------------------------------------------------------------- showing texts


def _wording() -> dict[str, str]:
    """The translations of the language in use; empty outside a page run, as in tests."""
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx

        if get_script_run_ctx(suppress_warning=True) is None:
            return {}
        import streamlit as st

        return st.session_state.get(_STATE, (ENGLISH, {}))[1]
    except Exception:  # noqa: BLE001 - wording must never be the reason a page fails
        return {}


def tr(text: str, *values) -> str:
    """`text` in the language in use, with `values` put in place of its {0}, {1} marks."""
    wording = _wording().get(text)
    if wording:
        try:
            return wording.format(*values) if values else wording
        except (IndexError, KeyError, ValueError):
            pass  # a translation with broken marks: fall back to English
    return text.format(*values) if values else text


def plural(count: int, one: str, many: str) -> str:
    """A counted thing in the language in use: plural(2, "{0} row", "{0} rows") is
    "2 rows". Both forms are on the Wording page; a language without a plural form
    gives both the same translation."""
    return tr(one if count == 1 else many, count)


def later(text: str) -> str:
    """Mark a text that is kept as a constant and translated where it is shown, with
    tr(CONSTANT). Returns it unchanged; the mark is what puts it on the Wording page."""
    return text


def use(path: Path | str | None = None) -> str:
    """Load the app's language for this page run.

    Called by app.py at the top of every run. Returns the language now in use.
    """
    import streamlit as st

    language = app_language(path)
    st.session_state[_STATE] = (language, translations(language, path))
    return language


def current() -> str:
    """The language of this page run."""
    import streamlit as st

    return st.session_state.get(_STATE, (ENGLISH, {}))[0]


# ---------------------------------------------------------------- the texts of the app


def _texts_in(source: str) -> list[str]:
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "id", getattr(node.func, "attr", None))
        # tr("text", ...), later("text") and plural(count, "one", "many")
        args = node.args[:1] if name in ("tr", "later") else node.args[1:3] if name == "plural" else []
        found += [a.value for a in args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
    return found


@lru_cache(maxsize=1)
def texts() -> tuple[str, ...]:
    """Every English text of the app, read from its own code, in a stable order.

    Texts that are nothing but values and punctuation, like "{0} · {1}", are left out:
    there is nothing in them to translate.
    """
    found: dict[str, None] = {}
    for file in sorted([*_ROOT.glob("*.py"), *_ROOT.glob("views/*.py")]):
        for text in _texts_in(file.read_text(encoding="utf-8")):
            if re.search(r"[^\W\d_]", re.sub(r"\{[^{}]*\}", "", text)):
                found.setdefault(text)
    return tuple(found)


def marks(text: str) -> set[str]:
    """The value marks in a text: {"0", "1"} for "from {0} to {1}"."""
    return set(re.findall(r"(?<!\{)\{(\d+)[^{}]*\}", text))


# ---------------------------------------------------------------- storage


def _connect(path):
    import db  # db raises its messages through tr(), so it cannot be imported above

    return db.connect(path)


def languages(path: Path | str | None = None) -> list[str]:
    """English, then the languages the admin has added, in the order added."""
    with _connect(path) as conn:
        added = [row[0] for row in conn.execute("SELECT name FROM languages ORDER BY id")]
    return [ENGLISH, *(name for name in added if name != ENGLISH)]


def add_language(name: str, path: Path | str | None = None) -> str:
    name = " ".join(str(name or "").split())
    if not name:
        raise ValueError(tr("A language needs a name."))
    if name.casefold() in {known.casefold() for known in languages(path)}:
        raise ValueError(tr("{0} is already a language of the app.", name))
    with _connect(path) as conn:
        conn.execute("INSERT INTO languages (name) VALUES (?)", (name,))
    return name


def remove_language(name: str, path: Path | str | None = None) -> None:
    """Remove a language with all its translations. If the app was shown in it, it goes back to English."""
    if name == ENGLISH:
        raise ValueError(tr("English is the language the app is written in; it stays."))
    with _connect(path) as conn:
        row = conn.execute("SELECT id FROM languages WHERE name = ?", (name,)).fetchone()
        if not row:
            return
        conn.execute("DELETE FROM translations WHERE language_id = ?", (row[0],))
        conn.execute("DELETE FROM languages WHERE id = ?", (row[0],))
        conn.execute(
            "DELETE FROM settings WHERE key = ? AND value = ?", (LANGUAGE_KEY, name)
        )


def translations(language: str, path: Path | str | None = None) -> dict[str, str]:
    """{English text: translation} of one language."""
    with _connect(path) as conn:
        return dict(
            conn.execute(
                "SELECT t.source, t.text FROM translations t"
                " JOIN languages l ON l.id = t.language_id WHERE l.name = ?",
                (language,),
            )
        )


def save_translations(
    language: str, changes: dict[str, str | None], path: Path | str | None = None
) -> int:
    """Set translations of `language`: {English text: translation}; empty removes one.

    A translation must keep the value marks of its English text. If any does not, none
    are saved. Returns how many texts changed.
    """
    cleaned: dict[str, str] = {}
    for source, text in changes.items():
        text = "" if text is None or text != text else str(text).strip()
        if text and marks(text) != marks(source):
            wanted = ", ".join("{" + m + "}" for m in sorted(marks(source))) or tr("none")
            raise ValueError(
                tr(
                    "The translation of “{0}” must keep the same marks as the English "
                    "text: {1}.",
                    source,
                    wanted,
                )
            )
        if text:
            try:
                text.format(*[0] * 20)  # numbers: they fit marks like {0:,} too
            except (IndexError, KeyError, ValueError):
                raise ValueError(
                    tr("The translation of “{0}” has a stray {{ or }}.", source)
                ) from None
        cleaned[source] = text
    with _connect(path) as conn:
        row = conn.execute("SELECT id FROM languages WHERE name = ?", (language,)).fetchone()
        if not row and language == ENGLISH:  # English gets a row once it is reworded
            row = (conn.execute("INSERT INTO languages (name) VALUES (?)", (ENGLISH,)).lastrowid,)
        if not row:
            raise ValueError(tr("{0} is not a language of the app.", language))
        for source, text in cleaned.items():
            if text:
                conn.execute(
                    "INSERT INTO translations (language_id, source, text) VALUES (?, ?, ?)"
                    " ON CONFLICT(language_id, source) DO UPDATE SET text = excluded.text",
                    (row[0], source, text),
                )
            else:
                conn.execute(
                    "DELETE FROM translations WHERE language_id = ? AND source = ?",
                    (row[0], source),
                )
    return len(cleaned)


def app_language(path: Path | str | None = None) -> str:
    """The language the admin chose: the whole app is shown in it, for everyone."""
    with _connect(path) as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (LANGUAGE_KEY,)).fetchone()
    return row[0] if row and row[0] in languages(path) else ENGLISH


def set_app_language(language: str, path: Path | str | None = None) -> None:
    if language not in languages(path):
        raise ValueError(tr("{0} is not a language of the app.", language))
    with _connect(path) as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (LANGUAGE_KEY, language),
        )
