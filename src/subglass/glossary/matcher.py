"""Stage A: find IT terms and replace them with tokens that survive translation."""

from __future__ import annotations

import html
import re

from subglass.contracts.models import GlossaryMatch, LockMode, SentinelStyle
from subglass.glossary.loader import GlossaryEntry

_NEGATIVE_WORDS = 3
_REQUIRED_WORDS = 5
# A dot ends a clause only before a space, so "Node.js" and "3.12" stay whole.
_CLAUSE_END = re.compile(r"[,;!?:—]|\.(?=\s|$)|\b(?:and|but|or|while|then)\b", re.IGNORECASE)
_WORD = re.compile(r"\S+")
_KEEP_TAG = re.compile(r'<keep id="(\d+)">.*?</keep>', re.DOTALL)


def nmt_token(index: int) -> str:
    return f"GLOSS{index:02d}"


def keep_tags_to_nmt_tokens(text: str) -> str:
    """Re-protect an XML-style string for a local model (cloud -> local fallback)."""
    return html.unescape(_KEEP_TAG.sub(lambda m: nmt_token(int(m[1])), text))


class GlossaryMatcher:
    def __init__(self, entries: dict[str, GlossaryEntry]) -> None:
        self._by_surface = {
            surface.lower(): entry
            for entry in entries.values()
            for surface in (entry.canonical_term, *entry.aliases)
        }
        longest_first = sorted(self._by_surface, key=len, reverse=True)
        self._pattern = re.compile(
            rf"(?<!\w)(?:{'|'.join(map(re.escape, longest_first)) or '(?!)'})(?!\w)", re.IGNORECASE
        )

    def protect(
        self, text: str, default_mode: LockMode, style: SentinelStyle, it_talk: bool = False
    ) -> tuple[str, list[GlossaryMatch]]:
        matches: list[GlossaryMatch] = []
        pieces: list[str] = []
        as_xml = style == "xml_keep"
        done = position = 0
        while found := self._pattern.search(text, position):
            start, end = found.span()
            entry = self._by_surface[found[0].lower()]
            if not _context_allows(entry, text, start, end, it_talk):
                position = start + 1  # a shorter term may still start inside the rejected one
                continue
            index = len(matches)
            surface = html.escape(found[0], quote=False)
            token = f'<keep id="{index}">{surface}</keep>' if as_xml else nmt_token(index)
            between = text[done:start]
            pieces += [html.escape(between, quote=False) if as_xml else between, token]
            matches.append(
                GlossaryMatch(
                    term_id=entry.term_id,
                    canonical_term=entry.canonical_term,
                    matched_surface=found[0],
                    category=entry.category,
                    start_char=start,
                    end_char=end,
                    placeholder_token=token,
                    lock_mode=entry.lock_mode or default_mode,
                    definition_short=entry.definition_short,
                    uk_gloss=entry.uk_gloss,
                    definition_ru=entry.definition_ru,
                    ru_gloss=entry.ru_gloss,
                    definition_en=entry.definition_en,
                )
            )
            done = position = end
        rest = text[done:]
        pieces.append(html.escape(rest, quote=False) if as_xml else rest)
        return "".join(pieces), matches


def _context_allows(entry: GlossaryEntry, text: str, start: int, end: int, it_talk: bool) -> bool:
    if entry.negative_context:
        left, right = _window(text, start, end, _NEGATIVE_WORDS)
        for pattern in entry.negative_context:
            for hit in re.finditer(pattern, text[left:right], re.IGNORECASE):
                if left + hit.start() <= start and end <= left + hit.end():
                    return False
    if (
        entry.term_id == "term_pod"
        and re.search(r"\bin\s+(?:Kubernetes|K8s),\s+(?:the\s+|a\s+)?$", text[:start], re.I)
        and not re.match(r"\s+of\b", text[end:], re.I)
    ):
        return True
    if entry.required_context and not (it_talk and entry.it_talk_is_enough):
        left, right = _window(text, start, end, _REQUIRED_WORDS)
        window = text[left:right]
        return any(re.search(p, window, re.IGNORECASE) for p in entry.required_context)
    return True


def _window(text: str, start: int, end: int, words: int) -> tuple[int, int]:
    """Up to `words` words on each side of the span, without leaving its clause."""
    left = max((m.end() for m in _CLAUSE_END.finditer(text, 0, start)), default=0)
    stop = _CLAUSE_END.search(text, end)
    right = stop.start() if stop else len(text)
    before = [m.start() for m in _WORD.finditer(text, left, start)]
    after = [m.end() for m in _WORD.finditer(text, end, right)]
    return (
        before[-words:][0] if before else start,
        after[:words][-1] if after else end,
    )
