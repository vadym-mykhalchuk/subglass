"""Glossary stage A -> translation -> glossary stage C."""

from __future__ import annotations

import re
import time
from collections.abc import Iterable, Mapping

from subglass.contracts.models import (
    GlossaryMatch,
    HealthCallback,
    LockMode,
    SentinelStyle,
    TranscriptSegment,
    TranslationSegment,
    ignore_health,
    now_ms,
)
from subglass.glossary.loader import GlossaryEntry, GlossaryRepository
from subglass.glossary.matcher import GlossaryMatcher
from subglass.glossary.restorer import restore
from subglass.mt.base import IdentityTranslationProvider, TranslationProvider
from subglass.mt.circuit_breaker import CircuitBreakerTranslationProvider

# Below this, most lines in a check on accented and noisy speech were nonsense; above -0.5, few.
_UNCERTAIN_LOGPROB = -0.7
# So many different IT terms within this time mean that the talk is about IT.
_TOPIC_TERMS = 3
_TOPIC_MS = 180_000
# Speech recognition often writes "cash" for "cache". In the captions of 800 IT talks about one
# "cash" in 14 was money, mostly near these words.
_CASH = re.compile(r"\b([Cc]a)sh(e[sd]|ing)?\b")
_MONEY = re.compile(
    r"\b(?:pay(?:s|ing|ments?)?|paid|money|dollars?|euros?|bitcoins?|credit cards?"
    r"|(?:raise|pile of) cash|cash (?:app|flow|out|register))\b",
    re.IGNORECASE,
)


def _cash_to_cache(text: str) -> str:
    """Correct this one mishearing, unless the phrase speaks about money."""
    if _MONEY.search(text):
        return text
    return _CASH.sub(lambda found: f"{found[1]}ch{found[2] or 'e'}", text)


class GlossaryTranslationService:
    """All the way from a recognised phrase to a finished subtitle.

    The terms of the glossary are replaced with stand-ins, the rest is translated, and the terms
    come back in the right place. This way "closure" does not become the closing of a road.
    """

    def __init__(
        self,
        repository: GlossaryRepository,
        provider: TranslationProvider,
        target_lang: str,
        lock_mode: LockMode = "exact",
        health_callback: HealthCallback = ignore_health,
        others: Mapping[str, TranslationProvider] | None = None,
    ) -> None:
        self.switch(provider, target_lang, others)
        self.lock_mode = lock_mode
        self._repository = repository
        self._health = health_callback
        self._entries: dict[str, GlossaryEntry] = {}
        self._matcher = GlossaryMatcher({})
        self._heard: dict[str, int] = {}

    def switch(
        self,
        provider: TranslationProvider,
        language: str,
        others: Mapping[str, TranslationProvider] | None = None,
    ) -> None:
        """`others` holds the providers for spoken languages that `provider` does not serve."""
        # Publish all values in one assignment, even if a request is in flight.
        self._route = (provider, language, others or {})

    @property
    def provider(self) -> TranslationProvider:
        return self._route[0]

    @property
    def providers(self) -> list[TranslationProvider]:
        return [self._route[0], *self._route[2].values()]

    @property
    def target_lang(self) -> str:
        return self._route[1]

    def warmup(self, languages: Iterable[str]) -> None:
        """Patterns for Russian or Ukrainian take 0.7 s to build. The first phrase must not wait."""
        self._load_glossary()
        for spoken in languages:
            self._matcher.protect("", "exact", "nmt_token", spoken=spoken)

    def _load_glossary(self) -> dict[str, GlossaryEntry]:
        """Prepare the matcher again when a glossary file has changed."""
        entries = self._repository.entries()
        if entries is not self._entries:
            self._entries, self._matcher = entries, GlossaryMatcher(entries)
        return entries

    def translate(self, transcript: TranscriptSegment) -> TranslationSegment:
        """Lock the terms, translate the rest and put the terms back."""
        started = time.perf_counter()
        entries = self._load_glossary()
        provider, target_lang, others = self._route  # the UI may swap them any time
        spoken = transcript.source_lang
        provider = others.get(spoken, provider)
        if not transcript.is_final and isinstance(provider, CircuitBreakerTranslationProvider):
            provider = provider.fallback  # a cloud service would bill every unfinished version
        style = provider.sentinel_style
        heard, protected, matches = self._lock_terms(transcript, style)
        if isinstance(provider, IdentityTranslationProvider):
            text, mt_latency_ms = heard, 0.0
        else:
            raw = provider.translate(protected, spoken, target_lang)
            text = restore(raw, matches, entries, style, target_lang, self._health)
            mt_latency_ms = (time.perf_counter() - started) * 1000
        return TranslationSegment(
            segment_id=transcript.segment_id,
            utterance_id=transcript.utterance_id,
            revision=transcript.revision,
            segment_end_ms=transcript.segment_end_ms,
            is_final=transcript.is_final,
            source_lang=spoken,
            target_lang=target_lang,
            source_text=heard,
            translated_text=text,
            locked_terms=matches,
            mt_latency_ms=mt_latency_ms,
            end_to_end_latency_ms=float(now_ms() - transcript.segment_end_ms),
            provider_id=provider.provider_id,
            uncertain=transcript.is_final and transcript.avg_logprob < _UNCERTAIN_LOGPROB,
        )

    def _lock_terms(
        self, transcript: TranscriptSegment, style: SentinelStyle
    ) -> tuple[str, str, list[GlossaryMatch]]:
        """The text with "cash" corrected, the same text with tokens, and the terms behind them."""
        heard, spoken = transcript.text, transcript.source_lang
        protected, matches = self._matcher.protect(heard, self.lock_mode, style, spoken=spoken)
        # Three different terms in three minutes prove that the talk is about IT.
        recent = self._recent_terms(transcript, matches)
        it_talk = len(recent) >= _TOPIC_TERMS
        if it_talk or any("cache" in term_id for term_id in recent):
            # Now everyday words such as "pod" or "commit" are terms too, so search again.
            heard = _cash_to_cache(heard)
            protected, matches = self._matcher.protect(
                heard, self.lock_mode, style, it_talk=it_talk, spoken=spoken
            )
        return heard, protected, matches

    def _recent_terms(
        self, transcript: TranscriptSegment, matches: list[GlossaryMatch]
    ) -> list[str]:
        """Only terms found without the topic's help count, or the topic would never end."""
        now = transcript.segment_end_ms
        heard = self._heard | {match.term_id: now for match in matches}
        if transcript.is_final:
            self._heard = heard
        return [term_id for term_id, at in heard.items() if 0 <= now - at < _TOPIC_MS]
