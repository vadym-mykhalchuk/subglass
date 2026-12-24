"""Stage C: put the locked terms back. A raw sentinel never leaves this module."""

from __future__ import annotations

import html
import re

from subglass.contracts.models import (
    GlossaryMatch,
    HealthCallback,
    PipelineHealthEvent,
    SentinelStyle,
    ignore_health,
)
from subglass.glossary.loader import GlossaryEntry

# What NMT models do to "GLOSS": change case, swap O and 0, transliterate it to Cyrillic.
_STEM = r"[gг][lл][o0о][sс]{1,2}"
_STRAY = re.compile(rf"(?<!\w){_STEM}[\s_-]*\d+[^\W\d_]*|</?keep\b[^>]*>", re.IGNORECASE)


def _sentinel(index: int) -> re.Pattern[str]:
    """Finds stand-in number `index` in every shape that translators leave it in."""
    # Trailing letters are a case ending the model glued on ("GLOSS00ом"); they go too.
    return re.compile(
        rf'<keep\s+id\s*=\s*["\'«“]?0*{index}["\'»”]?\s*>.*?</\s*keep\s*>'
        rf"|(?<!\w){_STEM}[\s_-]*0*{index}(?!\d)[^\W\d_]*",
        re.IGNORECASE | re.DOTALL,
    )


def restored_form(match: GlossaryMatch, entry: GlossaryEntry | None, target_lang: str) -> str:
    """How the term is written in the subtitle. The setting `lock_mode` decides."""
    if match.lock_mode == "preserve_plural_case":
        surface = match.matched_surface
        only_sentence_case = surface[1:] == surface[1:].lower()
        if only_sentence_case and match.canonical_term[0].islower():
            return surface[0].lower() + surface[1:]
        return surface
    name = match.canonical_term
    spoken = match.matched_surface.removesuffix("s")
    # "XSS" stays short in the subtitle; the card shows the full name.
    if " " not in spoken and sum(map(str.isupper, spoken)) > 1 and len(spoken) + 2 < len(name):
        name = spoken
    if match.lock_mode == "bilingual_gloss" and entry:
        gloss = {"uk": entry.uk_gloss, "ru": entry.ru_gloss}.get(target_lang)
        return f"{name} ({gloss})" if gloss else name
    return name


def restore(
    translated: str,
    matches: list[GlossaryMatch],
    entries: dict[str, GlossaryEntry],
    style: SentinelStyle,
    target_lang: str,
    health_callback: HealthCallback = ignore_health,
) -> str:
    """Put every term where the model left its token, or at the end when the token is gone."""
    # First private-use letters, so that a restored term is not taken for the next sentinel.
    slots = [chr(0xE000 + index) for index in range(len(matches))]
    text, missing = _find_sentinels(translated, slots)
    text = _STRAY.sub("", text)
    if style == "xml_keep":
        text = html.unescape(text)
    # A term whose stand-in is gone still has to appear in the subtitle.
    for index in missing:
        entry = entries.get(matches[index].term_id)
        text = _place_missing(text, entry.target_aliases if entry else [], slots[index])
    if missing:
        health_callback(
            PipelineHealthEvent(
                "glossary",
                "warning",
                "SENTINEL_RESTORE_FALLBACK",
                "The translation model dropped protected terms",
                {"dropped": len(missing), "locked": len(matches)},
            )
        )
    for slot, match in zip(slots, matches, strict=True):
        text = text.replace(slot, restored_form(match, entries.get(match.term_id), target_lang))
    return re.sub(r"\s{2,}", " ", text).strip()


def _find_sentinels(text: str, slots: list[str]) -> tuple[str, list[int]]:
    """Replace sentinel N with slot N. Also returns the numbers that the model has lost."""
    missing = []
    for index, slot in enumerate(slots):
        text, count = _sentinel(index).subn(slot, text)
        if not count:  # sometimes only "GL1D" or "PGL1" is left of "GLOSS01"
            stump = rf"(?<!\w)[A-Z]?GL0*{index}(?!\d)[A-Z]?(?!\w)"
            text, count = re.subn(stump, slot, text, count=1)
        if not count:
            missing.append(index)
    return text, missing


def _place_missing(text: str, aliases: list[str], slot: str) -> str:
    """The model may have translated the term instead of keeping it. Then its place is known."""
    for alias in aliases:
        pattern = re.compile(rf"(?<!\w){re.escape(alias)}(?!\w)", re.IGNORECASE)
        text, count = pattern.subn(slot, text, count=1)
        if count:
            return text
    return f"{text.rstrip()} [{slot}]"
