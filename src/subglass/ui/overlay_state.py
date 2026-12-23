"""Subtitle bookkeeping and geometry without any Qt import."""

from __future__ import annotations

import html
import re
from collections import OrderedDict
from collections.abc import Sequence

from subglass.contracts.models import (
    GlossaryMatch,
    RenderedUtterance,
    StatusBadge,
    TranslationSegment,
)

Rect = tuple[int, int, int, int]  # x, y, width, height
_REMEMBERED_UTTERANCES = 256
_CARD_WIDTH = 22  # in line heights
_STATUS: dict[StatusBadge, tuple[str, str]] = {
    "listening": ("Активно", "Активно"),
    "paused": ("Пауза", "Пауза"),
    "reconnecting": ("Підключення", "Подключение"),
    "error": ("Перевірте звук", "Проверьте звук"),
    "degraded": ("Резервна модель", "Резервная модель"),
}


def localized(language: str, uk: str, en: str, ru: str) -> str:
    return {"uk": uk, "ru": ru}.get(language, en)


def status_text(status: StatusBadge, ui_language: str) -> str:
    uk, ru = _STATUS[status]
    return localized(ui_language, uk, status.capitalize(), ru)


def card_language(target_lang: str, ui_language: str) -> str:
    """A definition reads best in the language of the subtitles, if the glossary has it."""
    return target_lang if target_lang in ("uk", "ru", "en") else ui_language


def term_card(term: GlossaryMatch, line_height: int, language: str) -> str:
    """Tooltip with the term, its translation and the definition."""
    gloss, text = term.uk_gloss, term.definition_short
    if language == "ru" and term.definition_ru:
        gloss, text = term.ru_gloss, term.definition_ru
    elif language == "en" and term.definition_en:
        gloss, text = "", term.definition_en
    # Qt would run markup from a shared glossary pack, down to fetching its pictures.
    name, gloss, text = map(html.escape, (term.canonical_term, gloss, text))
    title = f'<b style="color:#7ee0ff">{name}</b>'
    if gloss and gloss.lower() != name.lower():
        title += f' <span style="color:#b8c0cc">· {gloss}</span>'
    return f'<table width="{_CARD_WIDTH * line_height}"><tr><td>{title}<br>{text}</td></tr></table>'


def _confirmed(previous: str, current: str) -> int:
    """Length of the start of `current` that has the same words as `previous`."""
    end = 0
    for old, new in zip(re.finditer(r"\S+", previous), re.finditer(r"\S+", current), strict=False):
        if old[0].strip(".,!?…-").lower() != new[0].strip(".,!?…-").lower():
            break
        end = new.end()
    return end


class SubtitleState:
    """Keeps the newest utterances and rejects updates that arrive out of order."""

    def __init__(self, max_visible: int = 3, ttl_ms: int = 7000) -> None:
        self._max_visible = max_visible
        self._ttl_ms = ttl_ms
        self._seen: OrderedDict[str, tuple[int, bool]] = OrderedDict()  # revision, is_final
        self._shown: OrderedDict[str, RenderedUtterance] = OrderedDict()

    def apply(self, segment: TranslationSegment, now: int) -> bool:
        revision, committed = self._seen.get(segment.utterance_id, (0, False))
        if segment.revision <= revision or (committed and not segment.is_final):
            return False
        self._seen[segment.utterance_id] = (segment.revision, segment.is_final)
        self._seen.move_to_end(segment.utterance_id)
        while len(self._seen) > _REMEMBERED_UTTERANCES:
            self._seen.popitem(last=False)
        text, shown = segment.translated_text, self._shown.get(segment.utterance_id)
        self._shown[segment.utterance_id] = RenderedUtterance(
            utterance_id=segment.utterance_id,
            revision=segment.revision,
            source_text=segment.source_text,
            translated_text=text,
            locked_terms=segment.locked_terms,
            is_final=segment.is_final,
            created_ms=now,
            expires_ms=now + self._ttl_ms,
            uncertain=segment.uncertain,
            settled=0 if segment.is_final or not shown else _confirmed(shown.translated_text, text),
        )
        while len(self._shown) > self._max_visible:
            self._shown.popitem(last=False)
        return True

    def visible(self, now: int) -> list[RenderedUtterance]:
        for key in [k for k, u in self._shown.items() if u.expires_ms <= now]:
            del self._shown[key]
        return list(self._shown.values())


def utterance_html(utterance: RenderedUtterance) -> str:
    """Subtitle line where every locked term is an anchor the tooltip can find."""
    terms = {
        surface.lower(): term.term_id
        for term in utterance.locked_terms
        for surface in (
            term.canonical_term,
            term.matched_surface,
            term.matched_surface.removesuffix("s"),
        )
    }
    settled = utterance.is_final and not utterance.uncertain
    color = "#ffffff" if settled else "#b8c0cc"
    text = utterance.translated_text

    def plain(start: int, end: int) -> str:
        cut = max(start, min(end, utterance.settled))
        white = f'<span style="color:#ffffff">{html.escape(text[start:cut])}</span>'
        return (white if cut > start else "") + html.escape(text[cut:end])

    pieces: list[str] = ["≈ "] if utterance.uncertain else []
    done = 0
    if terms:
        longest_first = sorted(terms, key=len, reverse=True)
        pattern = rf"(?<!\w)(?:{'|'.join(map(re.escape, longest_first))})(?!\w)"
        for hit in re.finditer(pattern, text, re.IGNORECASE):
            pieces += [
                plain(done, hit.start()),
                f'<a href="{html.escape(terms[hit[0].lower()])}" style="color:#7ee0ff;'
                f'text-decoration:none">{html.escape(hit[0])}</a>',
            ]
            done = hit.end()
    pieces.append(plain(done, len(text)))
    # Centred text would move with every new word.
    return f'<p style="margin:2px;color:{color}">{"".join(pieces)}</p>'


def clamp_geometry_to_screens(saved: Rect, screens: Sequence[Rect]) -> Rect:
    """Move `saved` fully onto the screen that shows most of it, or onto `screens[0]`."""
    x, y, width, height = saved

    def visible_area(screen: Rect) -> int:
        sx, sy, sw, sh = screen
        return max(0, min(x + width, sx + sw) - max(x, sx)) * max(
            0, min(y + height, sy + sh) - max(y, sy)
        )

    sx, sy, sw, sh = max(screens, key=visible_area)
    width, height = min(width, sw), min(height, sh)
    return (
        min(max(x, sx), sx + sw - width),
        min(max(y, sy), sy + sh - height),
        width,
        height,
    )
