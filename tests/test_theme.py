"""The themes: readable, in step with config.toml, and switched per visitor."""
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest
from streamlit.proto.NewSession_pb2 import CustomThemeConfig
from streamlit.testing.v1 import AppTest

from match_event_search import theme as themes

CONFIG = Path(__file__).resolve().parents[1] / ".streamlit" / "config.toml"
DEFAULT_LABEL = themes.THEMES[themes.DEFAULT].label


def contrast(a: str, b: str) -> float:
    """WCAG contrast ratio of two hex colours."""
    def luminance(colour):
        parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def small_page():
    import streamlit as st

    from match_event_search.theme import theme_picker, use_theme
    theme = use_theme()
    st.text_input("Question", key="question")
    theme_picker(theme)
    st.write(theme.label)


@pytest.mark.parametrize("name", themes.THEMES)
def test_text_is_readable_on_every_surface(name):
    t = themes.THEMES[name]
    for text in (t.ink, t.muted, t.accent):
        for surface in (t.page, t.panel, t.soft):
            assert contrast(text, surface) >= 4.5, f"{text} on {surface}"
    for mark in (t.mark, t.second):
        assert contrast(mark, t.panel) >= 3, f"{mark} on {t.panel}"


def test_config_has_the_default_theme():
    config = tomllib.loads(CONFIG.read_text())["theme"]
    msg = CustomThemeConfig()
    themes._fill(msg, themes.THEMES[themes.DEFAULT])

    def snake(options):
        return {"".join("_" + c.lower() if c.isupper() else c for c in k): v for k, v in options.items()}
    assert config.pop("base") == "dark"
    side = config.pop("sidebar")
    assert snake(config) == {f.name: v for f, v in msg.ListFields() if isinstance(v, str)}
    assert snake(side) == {f.name: v for f, v in msg.sidebar.ListFields()}


def test_picking_a_theme_keeps_the_question_and_goes_in_the_address():
    page = AppTest.from_function(small_page).run()
    assert page.markdown[0].value == DEFAULT_LABEL
    page.text_input(key="question").set_value("a question").run()
    page.radio(key="theme_pick").set_value("slate").run()
    assert not page.exception
    assert page.markdown[0].value == "Slate and orange"
    assert page.query_params["theme"] == "slate"
    assert page.text_input(key="question").value == "a question"
    page.radio(key="theme_pick").set_value(themes.DEFAULT).run()
    assert "theme" not in page.query_params


def test_an_unknown_theme_in_the_address_gives_the_default():
    page = AppTest.from_function(small_page)
    page.query_params["theme"] = "nonsense"
    assert page.run().markdown[0].value == DEFAULT_LABEL


def test_each_session_is_sent_its_own_theme(monkeypatch):
    from streamlit.runtime.app_session import AppSession
    monkeypatch.setattr(AppSession, "_create_new_session_message", lambda self: SimpleNamespace(
        new_session=SimpleNamespace(custom_theme=CustomThemeConfig())))
    assert themes._install()
    sent = [AppSession._create_new_session_message(SimpleNamespace(_session_state=state))
            .new_session.custom_theme.background_color
            for state in ({themes._STATE: themes.THEMES["slate"]}, {themes._STATE: themes.THEMES["light"]}, {})]
    assert sent == [themes.THEMES["slate"].page, themes.THEMES["light"].page, ""]


def test_streamlit_still_has_the_function_the_themes_need():
    """If this fails after an update, the picker is hidden: see match_event_search/theme.py."""
    assert themes._install()


def test_without_that_function_the_default_is_used_and_the_picker_hidden(monkeypatch):
    monkeypatch.setattr(themes, "_install", lambda: False)
    page = AppTest.from_function(small_page)
    page.query_params["theme"] = "slate"
    page.run()
    assert page.markdown[0].value == DEFAULT_LABEL
    assert len(page.radio) == 0
