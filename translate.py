"""Automatic translation: fills in the wording of a language with the Claude API.

The admin reviews the result on the Wording page. Only the texts of the app itself
are sent (button names, messages); nothing that people typed into it.

The server needs credentials for the Claude API, normally the ANTHROPIC_API_KEY
environment variable. Without them a language can still be added and typed by hand.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import i18n
from i18n import tr

MODEL = "claude-opus-5-6"
CHUNK = 60  # texts per request: small enough to finish quickly and to show progress

_SYSTEM = """\
You translate the interface of a web app for a small team. The app is called Team Hub: \
people hand in daily work reports and track their jobs, and the admin and team managers \
keep a ledger of income and outcome per billing cycle.

You get a numbered list of English interface texts: button names, menu entries, table \
headings, help texts and messages. Translate each one into the language named by the user.

- Write what a native speaker would expect to read in an app: short, natural, consistent. \
Use the same word for the same thing everywhere.
- Marks like {0}, {1} or {0:,} stand for a value filled in later. Keep every mark of a text \
exactly as written, moved to where it belongs in the sentence.
- Keep Markdown (**bold**, `code`), line breaks, leading symbols such as "+ " and trailing \
punctuation such as ":" or "…".
- Keep the app name "Team Hub", file formats, and date patterns such as MM/YYYY unchanged.
- Return one translation for every number you were given."""

_FORMAT = {
    "type": "json_schema",
    "schema": {
        "type": "object",
        "properties": {
            "translations": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "n": {"type": "integer"},
                        "text": {"type": "string"},
                    },
                    "required": ["n", "text"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["translations"],
        "additionalProperties": False,
    },
}


class TranslateError(Exception):
    """Automatic translation could not run; the message says why, for the admin."""


def _client():
    import anthropic

    try:
        return anthropic.Anthropic()
    except anthropic.AnthropicError as err:
        raise TranslateError(_no_access()) from err


def _no_access() -> str:
    return tr(
        "Automatic translation is not set up: the server has no key for the Claude API "
        "(ANTHROPIC_API_KEY)."
    )


def _ask(client, language: str, chunk: list[str]) -> dict[str, str]:
    """Translate one chunk. Returns {English text: translation} for the usable answers."""
    import anthropic

    numbered = [{"n": n, "text": text} for n, text in enumerate(chunk)]
    try:
        response = client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            system=_SYSTEM,
            output_config={"effort": "low", "format": _FORMAT},
            # If the model declines a request, the API passes it on to another model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[
                {
                    "role": "user",
                    "content": f"Translate into: {language}\n\n"
                    + json.dumps(numbered, ensure_ascii=False, indent=1),
                }
            ],
        )
    except TypeError as err:  # the SDK found no credentials when building the request
        raise TranslateError(_no_access()) from err
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as err:
        raise TranslateError(
            tr("The Claude API did not accept the server's key: {0}", err.message)
        ) from err
    except anthropic.RateLimitError as err:
        raise TranslateError(
            tr("The Claude API is busy or the account is over its limit. Try again later.")
        ) from err
    except anthropic.APIStatusError as err:
        raise TranslateError(tr("The Claude API answered with an error: {0}", err.message)) from err
    except anthropic.APIConnectionError as err:
        raise TranslateError(
            tr("The server could not reach the Claude API. Check its internet connection.")
        ) from err

    if response.stop_reason != "end_turn":  # cut off, declined, or not in the format asked for
        return {}
    try:
        text = next(b.text for b in reversed(response.content) if b.type == "text")
        answers = json.loads(text)["translations"]
    except (StopIteration, ValueError, KeyError, TypeError):
        return {}
    found: dict[str, str] = {}
    for answer in answers:
        n, translated = answer.get("n"), answer.get("text")
        if isinstance(n, int) and 0 <= n < len(chunk) and isinstance(translated, str):
            found[chunk[n]] = translated
    return found


def fill(
    language: str,
    path: Path | str | None = None,
    progress: Callable[[int, int], None] | None = None,
    client=None,
) -> tuple[int, int]:
    """Translate every text of `language` that has no wording yet.

    Texts already translated are never touched. An answer that does not keep the marks
    of its English text is dropped, and that text stays empty for the admin to fill in.
    `progress(done, total)` is called after every request. Returns (filled, wanted).
    What was saved before an error stays saved.
    """
    if language == i18n.ENGLISH or language not in i18n.languages(path):
        raise ValueError(tr("{0} is not a language of the app.", language))
    have = i18n.translations(language, path)
    missing = [text for text in i18n.texts() if text not in have]
    if not missing:
        return 0, 0
    client = client or _client()
    filled = 0
    for start in range(0, len(missing), CHUNK):
        chunk = missing[start : start + CHUNK]
        for source, translated in _ask(client, language, chunk).items():
            try:
                i18n.save_translations(language, {source: translated}, path)
            except ValueError:
                continue  # lost a mark or has a stray brace: left for the admin
            if translated.strip():
                filled += 1
        if progress:
            progress(min(start + CHUNK, len(missing)), len(missing))
    return filled, len(missing)
