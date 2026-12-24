"""Routes to the local model after repeated cloud failures."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable

from subglass.contracts.models import (
    HealthCallback,
    PipelineHealthEvent,
    SentinelStyle,
    ignore_health,
)
from subglass.glossary.matcher import keep_tags_to_nmt_tokens
from subglass.mt.base import TranslationProvider

_MAX_FAILURES = 3
_WINDOW_S = 30.0
_COOLDOWN_S = 60.0


class CircuitBreakerTranslationProvider:
    """Every call is answered: a failed cloud request is retried locally at once."""

    def __init__(
        self,
        primary: TranslationProvider,
        fallback: TranslationProvider,
        health_callback: HealthCallback = ignore_health,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._primary = primary
        self.fallback = fallback
        self._health = health_callback
        self._clock = clock
        self._failures: deque[float] = deque()
        self._open_until: float | None = None
        self.provider_id = primary.provider_id

    @property
    def sentinel_style(self) -> SentinelStyle:
        return self._primary.sentinel_style

    @property
    def is_open(self) -> bool:
        """The cloud keeps failing and is left alone for a while."""
        return self._open_until is not None

    def translate(self, text: str, source_lang: str, target_lang: str) -> str:
        """Ask the cloud. When it fails or is left alone, ask the local model."""
        now = self._clock()
        # When the time is over, one request goes to the cloud again as a probe.
        if self._open_until is None or now >= self._open_until:
            try:
                result = self._primary.translate(text, source_lang, target_lang)
            except Exception as error:  # any cloud failure must still produce a subtitle
                self._record_failure(self._clock(), error)
            else:
                if self._open_until is not None:  # the half-open probe succeeded
                    self._open_until = None
                    self._failures.clear()
                self.provider_id = self._primary.provider_id
                return result
        self.provider_id = self.fallback.provider_id
        if self.sentinel_style == "xml_keep" and self.fallback.sentinel_style == "nmt_token":
            text = keep_tags_to_nmt_tokens(text)
        return self.fallback.translate(text, source_lang, target_lang)

    def _record_failure(self, now: float, error: Exception) -> None:
        """Three failures within 30 s leave the cloud alone for a minute."""
        if self._open_until is not None:  # the half-open probe failed
            self._open_until = now + _COOLDOWN_S
            return
        self._failures.append(now)
        while now - self._failures[0] > _WINDOW_S:
            self._failures.popleft()
        if len(self._failures) >= _MAX_FAILURES:
            self._failures.clear()
            self._open_until = now + _COOLDOWN_S
            self._health(
                PipelineHealthEvent(
                    "translator",
                    "warning",
                    "MT_PROVIDER_FALLBACK",
                    f"{self._primary.provider_id} keeps failing ({type(error).__name__}); "
                    f"using {self.fallback.provider_id}",
                )
            )
