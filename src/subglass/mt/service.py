"""Glossary stage A -> translation -> glossary stage C."""

from __future__ import annotations

import time
from collections.abc import Mapping

from subglass.contracts.models import (
    GlossaryMatch,
    HealthCallback,
    LockMode,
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


class GlossaryTranslationService:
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

    def translate(self, transcript: TranscriptSegment) -> TranslationSegment:
        started = time.perf_counter()
        entries = self._repository.entries()
        if entries is not self._entries:
            self._entries, self._matcher = entries, GlossaryMatcher(entries)
        provider, target_lang, others = self._route  # the UI may swap them any time
        spoken = transcript.source_lang
        provider = others.get(spoken, provider)
        if not transcript.is_final and isinstance(provider, CircuitBreakerTranslationProvider):
            provider = provider.fallback  # a cloud service would bill every unfinished version
        style = provider.sentinel_style
        protected, matches = self._matcher.protect(
            transcript.text, self.lock_mode, style, spoken=spoken
        )
        if self._is_it_talk(transcript, matches):
            protected, matches = self._matcher.protect(
                transcript.text, self.lock_mode, style, it_talk=True, spoken=spoken
            )
        if isinstance(provider, IdentityTranslationProvider):
            text, mt_latency_ms = transcript.text, 0.0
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
            source_text=transcript.text,
            translated_text=text,
            locked_terms=matches,
            mt_latency_ms=mt_latency_ms,
            end_to_end_latency_ms=float(now_ms() - transcript.segment_end_ms),
            provider_id=provider.provider_id,
            uncertain=transcript.is_final and transcript.avg_logprob < _UNCERTAIN_LOGPROB,
        )

    def _is_it_talk(self, transcript: TranscriptSegment, matches: list[GlossaryMatch]) -> bool:
        """Only terms found without the topic's help count, or the topic would never end."""
        now = transcript.segment_end_ms
        heard = self._heard | {match.term_id: now for match in matches}
        if transcript.is_final:
            self._heard = heard
        return sum(0 <= now - at < _TOPIC_MS for at in heard.values()) >= _TOPIC_TERMS
