"""Wording page: the admin adds languages and translates every text of the app."""

from __future__ import annotations

import io

import pandas as pd
import streamlit as st

import i18n
import translate
from i18n import tr
from ui import require_admin

require_admin()

languages = i18n.languages()
if st.session_state.get("wording_language") not in languages:
    # Open on the language being worked on: the one in use, else the first one added.
    st.session_state["wording_language"] = (
        i18n.current() if i18n.current() != i18n.ENGLISH else languages[-1]
    )


def bump() -> None:
    """Give the table and the upload box a fresh state."""
    st.session_state["wording_no"] = st.session_state.get("wording_no", 0) + 1


def set_app_language() -> None:
    i18n.set_app_language(st.session_state["wording_app"])


def add_language() -> None:
    try:
        name = i18n.add_language(st.session_state["wording_new"])
    except ValueError as err:
        st.toast(str(err), icon=":material/error:")
    else:
        st.session_state["wording_language"] = name
        st.session_state["wording_new"] = ""
        st.session_state["wording_fill"] = name  # translated automatically, further down


def fill_later(name: str) -> None:
    st.session_state["wording_fill"] = name


def remove_language(name: str) -> None:
    try:
        i18n.remove_language(name)
    except ValueError as err:
        st.toast(str(err), icon=":material/error:")
    else:
        st.session_state.pop("wording_language", None)
        st.toast(tr("Removed {0}", name))


def save_edits(language: str, key: str, shown: list[str]) -> None:
    """Save what was just typed in the table. Each text on its own, so one that is
    refused does not hold back the others."""
    edits = st.session_state[key]["edited_rows"]
    for at, change in edits.items():
        if "translation" not in change:
            continue
        try:
            i18n.save_translations(language, {shown[int(at)]: change["translation"]})
        except ValueError as err:
            st.toast(tr("Not saved: {0}", err), icon=":material/error:")
            bump()  # the table goes back to what is saved, so it never shows a refused text


# ---------------------------------------------------------------- the top line

title_col, language_col, app_col, add_col, file_col = st.columns(
    [3, 1.4, 1.4, 1, 1], vertical_alignment="bottom"
)
title_col.title(tr("Wording"))
language = language_col.selectbox(
    tr("Language"),
    languages,
    key="wording_language",
    help=tr("The language you are translating."),
)
app_col.selectbox(
    tr("App language"),
    languages,
    index=languages.index(i18n.app_language()),
    key="wording_app",
    on_change=set_app_language,
    help=tr("The language the whole app is shown in, for everyone, the login screen included."),
)
with add_col.popover(tr("Languages"), icon=":material/translate:", width="stretch"):
    # A form, so the name typed is read together with the press of the button.
    with st.form("wording_add", border=False):
        st.text_input(
            tr("New language"),
            key="wording_new",
            placeholder=tr("For example: Tiếng Việt"),
        )
        st.form_submit_button(tr("Add language"), type="primary", on_click=add_language)
    if language != i18n.ENGLISH:
        st.divider()
        st.caption(
            tr(
                "Translates the texts of {0} that are still empty. Texts you already have "
                "are not changed.",
                language,
            )
        )
        st.button(
            tr("Fill in empty texts"),
            icon=":material/auto_awesome:",
            on_click=fill_later,
            args=(language,),
        )
        st.divider()
        st.caption(
            tr(
                "Removing {0} deletes all its translations. If the app is shown in it, the app "
                "goes back to English.",
                language,
            )
        )
        st.button(tr("Remove {0}", language), on_click=remove_language, args=(language,))

# ---------------------------------------------------------------- automatic translation

filling = st.session_state.pop("wording_fill", None)
if filling in languages and filling != i18n.ENGLISH:
    bar = st.progress(0.0, text=tr("Translating into {0}…", filling))

    def show(done: int, total: int) -> None:
        bar.progress(
            done / total,
            text=tr("Translating into {0}: {1} of {2} texts", filling, done, total),
        )

    try:
        filled, wanted = translate.fill(filling, progress=show)
    except translate.TranslateError as err:
        st.session_state["wording_notice"] = (
            "warning",
            tr(
                "{0} The texts of {1} that are still empty can be typed by hand.",
                err,
                filling,
            ),
        )
    else:
        st.session_state["wording_notice"] = (
            "success",
            tr(
                "Translated {0} of {1} texts into {2}. Read them through and correct "
                "what is not right.",
                filled,
                wanted,
                filling,
            )
            if wanted
            else tr("{0} has no empty texts left.", filling),
        )
    bump()
    st.rerun()

notice = st.session_state.pop("wording_notice", None)
if notice:
    getattr(st, notice[0])(notice[1])

# ---------------------------------------------------------------- the texts

english = language == i18n.ENGLISH
saved = i18n.translations(language)
texts = pd.DataFrame({"english": list(i18n.texts())})
texts["translation"] = pd.Series([saved.get(text) for text in texts["english"]], dtype="object")
done = int(texts["translation"].notna().sum())

with file_col.popover(tr("Excel"), icon=":material/table_view:", width="stretch"):
    st.caption(
        tr(
            "Download the texts, fill in the second column, and upload the file again. Rows "
            "left empty in the file are not changed."
        )
    )
    book = io.BytesIO()
    texts.rename(columns={"english": "English", "translation": language}).to_excel(
        book, index=False
    )
    st.download_button(
        tr("Download"),
        book.getvalue(),
        file_name=f"wording-{language}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        icon=":material/download:",
    )
    upload = st.file_uploader(
        tr("Upload the filled-in file"),
        type=["xlsx"],
        key=f"wording_upload_{st.session_state.get('wording_no', 0)}",
    )
    if upload is not None:
        try:
            sheet = pd.read_excel(upload, dtype=str).iloc[:, :2].dropna()
            known = set(i18n.texts())
            changes = {a: b for a, b in sheet.itertuples(index=False) if a in known and b.strip()}
            i18n.save_translations(language, changes)
        except (ValueError, IndexError) as err:
            st.error(str(err) or tr("This file could not be read."))
        else:
            bump()
            st.toast(tr("{0} texts taken from the file", len(changes)))
            st.rerun()

st.caption(
    (
        tr(
            "Reword any English text of the app here, its name included. A text left empty "
            "stays as it is."
        )
        if english
        else tr(
            "Type the {0} wording next to each English text. A text left empty is shown in "
            "English.",
            language,
        )
    )
    + " "
    + tr(
        "Marks like {0} stand for a value that is filled in, such as a name or a number: "
        "keep them, in any order. Changes are saved as you type and show on the next page you "
        "open.",
        "{0}",
    )
)

search_col, missing_col, count_col = st.columns([2, 1, 2], vertical_alignment="center")
search = search_col.text_input(
    tr("Search"),
    placeholder=tr("Search the texts"),
    label_visibility="collapsed",
    icon=":material/search:",
)
only_missing = missing_col.toggle(tr("Only empty ones"))
count_col.progress(
    done / max(len(texts), 1),
    text=tr("{0} of {1} texts reworded", done, len(texts))
    if english
    else tr("{0} of {1} texts translated", done, len(texts)),
)

view = texts
if search.strip():
    word = search.strip().casefold()
    view = view[
        view["english"].str.casefold().str.contains(word, regex=False)
        | view["translation"].fillna("").str.casefold().str.contains(word, regex=False)
    ]
if only_missing:
    view = view[view["translation"].isna()]

if view.empty:
    st.info(tr("No text matches."))
else:
    key = f"wording_{language}_{st.session_state.get('wording_no', 0)}_{only_missing}_{search.strip()}"
    st.data_editor(
        view,
        key=key,
        hide_index=True,
        width="stretch",
        height=min(36 + 35 * len(view) + 10, 640),
        num_rows="fixed",
        placeholder="",
        on_change=save_edits,
        args=(language, key, view["english"].tolist()),
        column_config={
            "english": st.column_config.TextColumn(tr("English"), disabled=True, width="large"),
            "translation": st.column_config.TextColumn(
                tr("Shown as") if english else language, width="large"
            ),
        },
    )
