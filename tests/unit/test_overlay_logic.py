import sys
from dataclasses import replace
from pathlib import Path

import pytest

from subglass.contracts.models import GlossaryMatch, TranslationSegment
from subglass.ui.overlay_state import (
    _OBSCENE,
    SubtitleState,
    card_language,
    clamp_geometry_to_screens,
    utterance_html,
)

CLOSURE = GlossaryMatch("term_closure", "closure", "closures", "x", 0, 8, "GLOSS00", "exact", "d")


def segment(
    name: str, revision: int = 1, final: bool = True, text: str = "t", terms: tuple = ()
) -> TranslationSegment:
    return TranslationSegment(
        name, name, revision, 0, final, "en", "uk", "s", text, list(terms), 0.0, 0.0, "mock"
    )


def test_module_does_not_need_qt() -> None:
    import subprocess

    code = "import sys; sys.modules['PyQt6'] = None; import subglass.ui.overlay_state"
    subprocess.run([sys.executable, "-c", code], check=True)


def test_card_language_without_polish_definitions() -> None:
    assert (card_language("ru", "uk"), card_language("pl", "en")) == ("ru", "en")


def test_stale_updates_are_ignored() -> None:
    state = SubtitleState()
    assert state.apply(segment("a", 2, final=False, text="two"), 0)
    assert not state.apply(segment("a", 1, final=False, text="one"), 0)
    assert not state.apply(segment("a", 2, final=False, text="again"), 0)
    assert state.apply(segment("a", 3, text="final"), 0)
    assert not state.apply(segment("a", 4, final=False, text="late partial"), 0)
    assert [u.translated_text for u in state.visible(0)] == ["final"]


def test_window_of_three_and_ttl() -> None:
    state = SubtitleState(max_visible=3, ttl_ms=1000)
    for i, name in enumerate("abcd"):
        state.apply(segment(name), i * 100)
    assert [u.utterance_id for u in state.visible(300)] == ["b", "c", "d"]
    assert [u.utterance_id for u in state.visible(1200)] == ["d"]
    assert state.visible(1300) == []
    assert not state.apply(segment("d"), 1300)  # expired, but still remembered


def test_memory_of_old_utterances_is_bounded() -> None:
    state = SubtitleState()
    for i in range(1000):
        state.apply(segment(str(i)), 0)
    assert len(state._seen) == 256


def test_terms_become_anchors_and_text_is_escaped() -> None:
    state = SubtitleState()
    text = "<b>Closures</b> & closure, enclosure"
    state.apply(segment("a", text=text, terms=(CLOSURE,)), 0)
    html = utterance_html(state.visible(0)[0])
    assert html.count('<a href="term_closure"') == 2
    assert "&lt;b&gt;" in html and "&amp;" in html and "<b>" not in html
    assert "enclosure" in html


def test_shortened_plural_abbreviation_is_highlighted() -> None:
    state = SubtitleState()
    vms = replace(
        CLOSURE, term_id="term_vm", canonical_term="virtual machine", matched_surface="VMs"
    )
    state.apply(segment("a", text="дві VM", terms=(vms,)), 0)
    assert '<a href="term_vm"' in utterance_html(state.visible(0)[0])


def test_unfinished_line_shows_only_words_that_two_versions_agree_on() -> None:
    state = SubtitleState(ttl_ms=1000)
    lines = []
    for revision, text in enumerate(
        ["Кеш про-", "Кеш вирішує", "Кеш вирішує, це", "Кеші, це", "Кеші, це <всі>", "Кеші."], 1
    ):
        state.apply(segment("a", revision, final=revision == 6, text=text), revision * 500)
        lines.append([u.translated_text for u in state.visible(revision * 500)])
    # Version 4 disagrees, but the shown words wait for the next pair that agrees.
    assert lines == [[], ["Кеш"], ["Кеш вирішує,"], ["Кеш вирішує,"], ["Кеші, це"], ["Кеші."]]


def test_obscene_words_are_hidden_in_doubtful_lines() -> None:
    state = SubtitleState()
    state.apply(replace(segment("a", text="Они трахаются, <тут>"), uncertain=True), 0)
    state.apply(segment("b", text="Они трахаются"), 0)
    doubtful, sure = map(utterance_html, state.visible(0))
    assert "≈ Они …, &lt;тут&gt;" in doubtful and "Они трахаются" in sure


def test_obscene_words_are_recognised() -> None:
    words = """трахнул Отъебись ёбаный їбати заєбав йобаний нахуй хуёвый охуенно хуйня пиздец пізда
    блять бля сука сучка курва мудак говно гівно дерьмо жопа дупа насрать дрочить пидор підарас хер
    kurwa spierdalaj pojebany chuj motherfucker BULLSHIT shit bitch"""
    assert _OBSCENE.sub("", words).split() == []


def test_ordinary_words_are_not_obscene() -> None:
    words = """страх застрахуй трахея плохую сухую хуже худой хулиган поїзд пізно запізнився себе
    хлеб небо учеба требует потреба ребёнок EBITDA ебитда йобібайт сукупність сукня суккулент
    сучасний бляха бляшанка мудрый главное дублікат дуплекс сразу сравнить средний заранее
    підорожник підорвати підозра Херсон херувим жолоб dup duplicate ruch mishap Scunthorpe"""
    pack = Path(__file__).parents[2] / "assets/glossaries/en_it_core.json"
    assert _OBSCENE.findall(words + pack.read_text("utf-8")) == []


def test_doubtful_line_looks_different() -> None:
    state = SubtitleState()
    state.apply(segment("a", text="sure"), 0)
    state.apply(replace(segment("b", text="maybe"), uncertain=True), 0)
    sure, doubtful = map(utterance_html, state.visible(0))
    assert "≈" not in sure and "#ffffff" in sure
    assert "≈ maybe" in doubtful and "#ffffff" not in doubtful


PRIMARY, LEFT = (0, 0, 1920, 1040), (-1280, 0, 1280, 1000)


@pytest.mark.parametrize(
    ("saved", "screens", "expected"),
    [
        ((100, 100, 960, 180), [PRIMARY], (100, 100, 960, 180)),
        ((-1000, 700, 960, 180), [PRIMARY, LEFT], (-1000, 700, 960, 180)),
        ((-1000, 700, 960, 180), [PRIMARY], (0, 700, 960, 180)),
        ((5000, 5000, 960, 180), [PRIMARY, LEFT], (960, 860, 960, 180)),
        ((1800, 1000, 960, 180), [PRIMARY], (960, 860, 960, 180)),
        ((0, 0, 4000, 3000), [PRIMARY], (0, 0, 1920, 1040)),
    ],
)
def test_geometry_is_clamped(saved, screens, expected) -> None:
    assert clamp_geometry_to_screens(saved, screens) == expected
