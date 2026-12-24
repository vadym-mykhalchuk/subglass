"""Stage A: find IT terms and replace them with tokens that survive translation.

In Russian and Ukrainian speech the terms are also found by their translations in the glossary.
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable, Iterator
from functools import partial

from subglass.contracts.models import GlossaryMatch, LockMode, SentinelStyle
from subglass.glossary.loader import GlossaryEntry

_NEGATIVE_WORDS = 3
_REQUIRED_WORDS = 5
# A dot ends a clause only before a space, so "Node.js" and "3.12" stay whole.
_CLAUSE_END = re.compile(r"[,;!?:—]|\.(?=\s|$)|\b(?:and|but|or|while|then)\b", re.IGNORECASE)
_WORD = re.compile(r"\S+")
# Translations that people also say outside IT, so they count only in a talk about it.
_EVERYDAY = re.compile(
    "term_(?:anti_aliasing|arena_allocator|chain_of_trust|circuit_breaker|closure|concurrency"
    "|daemon|early_stopping|edge_case|endpoint|enum|honeypot|immutable|knowledge_base|latency"
    "|leader_election|mixin|pipeline|proof_of_concept|public_cloud|qa|quality_of_service"
    "|random_forest|rollback|shared_secret|singleton|sso|state_management|struct_type|ttl"
    "|ubiquitous_language)"
)
_CYRILLIC = re.compile(r"[а-яіїєґ]", re.IGNORECASE)
# Whisper writes both "кэш" and "кеш". Each pair is one letter long, so positions stay the same.
_ONE_SPELLING = str.maketrans("эёЭЁ’", "ееЕЕ'")
_LITTLE_WORDS = {"без", "для", "или", "как", "под", "при", "про"}
_ENDING = re.compile(r"(?:[ыиоі][ймх]|[аяое][яею]|[ыи]е|[аеиоуыюяйьіїє])$")
_KEEP_TAG = re.compile(r'<keep id="(\d+)">.*?</keep>', re.DOTALL)


def nmt_token(index: int) -> str:
    """The stand-in for term `index`: an invented word that translators mostly leave alone."""
    return f"GLOSS{index:02d}"


def keep_tags_to_nmt_tokens(text: str) -> str:
    """Re-protect an XML-style string for a local model (cloud -> local fallback)."""
    return html.unescape(_KEEP_TAG.sub(lambda m: nmt_token(int(m[1])), text))


def _any_form(word: str) -> str:
    """A pattern for a Russian or Ukrainian word in any case and number.

    shortcut: rules instead of a dictionary, so rare changes inside a word ("время", "времени")
    are missed; take a morphology library if people notice.
    """
    if len(word) < 3 or word in _LITTLE_WORDS or not _CYRILLIC.search(word):
        return re.escape(word)
    stem = re.escape(_ENDING.sub("", word))
    stem = re.sub(r"і([бвгґджзклмнпрстфхцчшщ]|ст)$", r"[іоеї]\1", stem)  # потік, потоку
    stem = re.sub(r"(?<=..)([оеє])([клнц])$", r"\1?\2", stem)  # список, списка
    for letter, other in ("гз", "кц", "хс"):  # черга, черзі
        stem = re.sub(f"{letter}$", f"[{letter}{other}]", stem)
    return stem + "[аеиіїоуыюяєйьвгмх]{0,3}"


class GlossaryMatcher:
    """Finds the terms of the glossary in a phrase.

    All terms make one regular expression with the longest first, so "cache hit" wins over "cache".
    Russian and Ukrainian speech needs another one each, built when that language is first heard.
    """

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
        self._entries = entries
        self._native: dict[str, tuple[re.Pattern[str], list[GlossaryEntry]]] = {}

    def _translated(self, spoken: str) -> tuple[re.Pattern[str], list[GlossaryEntry]]:
        """Finds English terms too. Group N is the translation of the N-th entry."""
        if spoken not in self._native:
            # Collect the translations that can be searched for: one name, without its explanation.
            names: dict[str, GlossaryEntry] = {}
            for entry in self._entries.values():
                gloss = entry.ru_gloss if spoken == "ru" else entry.uk_gloss
                name = re.sub(r"\s*\(.*?\)", "", gloss).translate(_ONE_SPELLING).lower()
                usable = _CYRILLIC.search(name) and not re.search(r"[,;/]", name)
                if usable and name not in _LITTLE_WORDS:
                    names.setdefault(name, entry)
            longest_first = sorted(names, key=len, reverse=True)
            # Each name in all its cases is one group. Its number leads to the entry.
            forms = [
                "(" + r"[\s-]+".join(map(_any_form, re.split(r"[\s-]+", name))) + ")"
                for name in longest_first
            ]
            pattern = rf"(?<!\w)(?:{'|'.join(forms)})(?!\w)|{self._pattern.pattern}"
            entries = [names[name] for name in longest_first]
            self._native[spoken] = (re.compile(pattern, re.IGNORECASE), entries)
        return self._native[spoken]

    def protect(
        self,
        text: str,
        default_mode: LockMode,
        style: SentinelStyle,
        it_talk: bool = False,
        spoken: str = "en",
    ) -> tuple[str, list[GlossaryMatch]]:
        """`text` with a token instead of every term, and the terms in the order of the tokens."""
        as_xml = style == "xml_keep"
        plain: Callable[[str], str] = partial(html.escape, quote=False) if as_xml else str
        matches: list[GlossaryMatch] = []
        pieces: list[str] = []
        done = 0
        for start, end, entry in self._find(text, it_talk, spoken):
            index, heard = len(matches), text[start:end]
            token = f'<keep id="{index}">{plain(heard)}</keep>' if as_xml else nmt_token(index)
            pieces += [plain(text[done:start]), token]
            matches.append(
                GlossaryMatch(
                    term_id=entry.term_id,
                    canonical_term=entry.canonical_term,
                    matched_surface=heard,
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
            done = end
        pieces.append(plain(text[done:]))
        return "".join(pieces), matches

    def _find(
        self, text: str, it_talk: bool, spoken: str
    ) -> Iterator[tuple[int, int, GlossaryEntry]]:
        """`(start, end, entry)` from left to right, only where the context means the IT term."""
        native = spoken in ("ru", "uk")
        pattern, translated = self._translated(spoken) if native else (self._pattern, [])
        searched = text.translate(_ONE_SPELLING) if native else text
        position = 0
        while found := pattern.search(searched, position):
            start, end = found.span()
            group = found.lastindex
            entry = translated[group - 1] if group else self._by_surface[found[0].lower()]
            if native:
                allowed = it_talk or not _is_everyday(entry)
            else:
                allowed = _context_allows(entry, text, start, end, it_talk)
            if allowed:
                yield start, end, entry
            # A shorter term may still start inside a rejected one.
            position = end if allowed else start + 1


def _is_everyday(entry: GlossaryEntry) -> bool:
    """People say this Russian or Ukrainian translation outside IT too.

    The context rules of the glossary are written for English, so here a rule only means that the
    English word is an everyday one. "Ram" is, but "оперативная память" is not.
    """
    if entry.term_id == "term_ram":
        return False
    return bool(entry.required_context or _EVERYDAY.fullmatch(entry.term_id))


def _context_allows(entry: GlossaryEntry, text: str, start: int, end: int, it_talk: bool) -> bool:
    """Can this be the IT term? A road closure and a pod of whales are not."""
    # 1. Words nearby that rule the term out.
    if entry.negative_context:
        # Only within the same clause: "pea pods, and the pod restarts" holds one of each.
        left, right = _window(text, start, end, _NEGATIVE_WORDS)
        names = [name.lower() for name in (entry.canonical_term, *entry.aliases)]
        for pattern in entry.negative_context:
            for hit in re.finditer(pattern, text[left:right], re.IGNORECASE):
                # "road closure" forbids only the closure inside it, "cars" any V8 engine nearby.
                inside = left + hit.start() <= start and end <= left + hit.end()
                if inside or not any(name in hit[0].lower() for name in names):
                    return False
    # 2. "In Kubernetes, the pod": the comma would hide the word that proves the term.
    if (
        entry.term_id == "term_pod"
        and re.search(r"\bin\s+(?:Kubernetes|K8s),\s+(?:the\s+|a\s+)?$", text[:start], re.I)
        and not re.match(r"\s+of\b", text[end:], re.I)
    ):
        return True
    # 3. Words nearby without which it stays an everyday word.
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
