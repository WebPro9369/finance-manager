"""Wording: languages, translations and the texts read from the code."""

import pytest

import i18n


@pytest.fixture
def path(tmp_path):
    return tmp_path / "finance.db"


def test_text_without_a_page_run_is_english():
    assert i18n.tr("Save changes") == "Save changes"
    assert i18n.tr("Saved: {0} added", 3) == "Saved: 3 added"
    assert i18n.plural(1, "{0} row", "{0} rows") == "1 row"
    assert i18n.plural(4, "{0} row", "{0} rows") == "4 rows"
    assert i18n.later("Total") == "Total"


def test_the_texts_of_the_app_are_read_from_its_code():
    texts = i18n.texts()
    assert len(texts) == len(set(texts)) > 300
    # a plain tr(), a later() constant, both forms of a plural(), a menu name, the app name
    for text in ("Save changes", "Team manager", "{0} row", "{0} rows", "Wording", "Team Hub"):
        assert text in texts
    # every text can take its values: the marks run from {0} without a gap
    for text in texts:
        marks = sorted(int(mark) for mark in i18n.marks(text))
        assert marks == list(range(len(marks))), text
        if marks:
            text.format(*[1] * len(marks))


def test_languages(path):
    assert i18n.languages(path) == ["English"]
    assert i18n.add_language("  Tiếng  Việt ", path) == "Tiếng Việt"
    i18n.add_language("Deutsch", path)
    assert i18n.languages(path) == ["English", "Tiếng Việt", "Deutsch"]
    with pytest.raises(ValueError, match="already a language"):
        i18n.add_language("deutsch", path)
    with pytest.raises(ValueError, match="already a language"):
        i18n.add_language("english", path)
    with pytest.raises(ValueError, match="needs a name"):
        i18n.add_language("  ", path)
    with pytest.raises(ValueError, match="it stays"):
        i18n.remove_language("English", path)


def test_translations_are_saved_changed_and_removed(path):
    i18n.add_language("Deutsch", path)
    assert (
        i18n.save_translations(
            "Deutsch", {"Save changes": " Speichern ", "Log out": "Abmelden"}, path
        )
        == 2
    )
    assert i18n.translations("Deutsch", path) == {
        "Save changes": "Speichern",
        "Log out": "Abmelden",
    }
    i18n.save_translations("Deutsch", {"Save changes": "Sichern", "Log out": ""}, path)
    assert i18n.translations("Deutsch", path) == {"Save changes": "Sichern"}
    i18n.save_translations("Deutsch", {"Save changes": None}, path)
    assert i18n.translations("Deutsch", path) == {}
    with pytest.raises(ValueError, match="not a language"):
        i18n.save_translations("Klingon", {"Log out": "x"}, path)


def test_a_translation_keeps_the_marks_of_its_text(path):
    i18n.add_language("Deutsch", path)
    source = "Nobody in {0} has entries yet. {1}"
    i18n.save_translations("Deutsch", {source: "{1} Niemand in {0}."}, path)  # any order
    for wrong in ("Niemand in {0}.", "Niemand in {0} {1} {2}.", "Niemand."):
        with pytest.raises(ValueError, match="must keep the same marks"):
            i18n.save_translations("Deutsch", {source: wrong}, path)
    with pytest.raises(ValueError, match="stray"):
        i18n.save_translations("Deutsch", {"Log out": "Abmelden }"}, path)
    # one refused text holds back the whole save
    with pytest.raises(ValueError):
        i18n.save_translations("Deutsch", {"Log out": "Abmelden", source: "x"}, path)
    assert "Log out" not in i18n.translations("Deutsch", path)
    # a format like {1:,} still counts as mark 1
    i18n.save_translations("Deutsch", {"{0} can be {1:,} long": "{0}: höchstens {1}"}, path)


def test_english_can_be_reworded(path):
    assert i18n.translations("English", path) == {}
    i18n.save_translations("English", {"Team Hub": "Acme Desk"}, path)
    assert i18n.translations("English", path) == {"Team Hub": "Acme Desk"}
    assert i18n.languages(path) == ["English"]
    i18n.add_language("Deutsch", path)
    assert i18n.languages(path) == ["English", "Deutsch"]


def test_app_language(path):
    i18n.add_language("Deutsch", path)
    assert i18n.app_language(path) == "English"
    i18n.set_app_language("Deutsch", path)
    assert i18n.app_language(path) == "Deutsch"
    with pytest.raises(ValueError, match="not a language"):
        i18n.set_app_language("Klingon", path)
    # removing the language the app is shown in puts the app back in English
    i18n.save_translations("Deutsch", {"Log out": "Abmelden"}, path)
    i18n.remove_language("Deutsch", path)
    assert i18n.languages(path) == ["English"]
    assert i18n.app_language(path) == "English"
    i18n.add_language("Deutsch", path)
    assert i18n.translations("Deutsch", path) == {}


class FakeClaude:
    """Stands in for the Claude API: answers every request with `reply(texts)`."""

    def __init__(self, reply, stop_reason="end_turn"):
        self.reply, self.stop_reason, self.asked = reply, stop_reason, []
        self.beta = self.messages = self

    def create(self, **request):
        import json
        from types import SimpleNamespace

        asked = json.loads(request["messages"][0]["content"].split("\n\n", 1)[1])
        self.asked.append(request)
        answers = [{"n": item["n"], "text": self.reply(item["text"])} for item in asked]
        block = SimpleNamespace(type="text", text=json.dumps({"translations": answers}))
        return SimpleNamespace(stop_reason=self.stop_reason, content=[block])


def test_fill_translates_only_the_empty_texts(path):
    import translate

    i18n.add_language("Deutsch", path)
    i18n.save_translations("Deutsch", {"Log out": "Abmelden"}, path)
    seen = []
    claude = FakeClaude(lambda text: "DE " + text)
    filled, wanted = translate.fill(
        "Deutsch", path, progress=lambda done, total: seen.append((done, total)), client=claude
    )
    total = len(i18n.texts())
    assert (filled, wanted) == (total - 1, total - 1)
    saved = i18n.translations("Deutsch", path)
    assert saved["Log out"] == "Abmelden"  # what the admin wrote stays
    assert saved["Log in"] == "DE Log in"
    assert seen[-1] == (total - 1, total - 1) and len(seen) == len(claude.asked)
    assert "Deutsch" in claude.asked[0]["messages"][0]["content"]
    assert translate.fill("Deutsch", path, client=claude) == (0, 0)  # nothing left to do


def test_fill_drops_answers_that_lose_a_mark(path):
    import translate

    i18n.add_language("Deutsch", path)
    filled, wanted = translate.fill("Deutsch", path, client=FakeClaude(lambda text: "ohne Marken"))
    saved = i18n.translations("Deutsch", path)
    assert filled == len(saved) < wanted
    assert all(not i18n.marks(source) for source in saved)


def test_fill_survives_an_unusable_answer_and_refuses_english(path):
    import translate

    i18n.add_language("Deutsch", path)
    cut_off = FakeClaude(lambda text: text, stop_reason="max_tokens")
    assert translate.fill("Deutsch", path, client=cut_off)[0] == 0
    assert i18n.translations("Deutsch", path) == {}
    with pytest.raises(ValueError, match="not a language"):
        translate.fill("English", path, client=cut_off)


def test_fill_says_when_the_server_has_no_key(path, monkeypatch):
    import translate

    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(path.parent))  # no saved sign-in either
    i18n.add_language("Deutsch", path)
    with pytest.raises(translate.TranslateError, match="ANTHROPIC_API_KEY"):
        translate.fill("Deutsch", path)
