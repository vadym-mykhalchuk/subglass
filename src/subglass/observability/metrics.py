"""Bounded in-memory latency samples and counters."""

from __future__ import annotations

import threading
from collections import Counter, deque

import numpy as np


class MetricsRegistry:
    """Shared by all threads. It keeps the last `window` values of a stage, so it does not grow."""

    def __init__(self, window: int = 1000) -> None:
        self._window = window
        self._samples: dict[str, deque[float]] = {}
        self._counters: Counter[str] = Counter()
        self._lock = threading.Lock()

    def record(self, stage: str, latency_ms: float) -> None:
        with self._lock:
            self._samples.setdefault(stage, deque(maxlen=self._window)).append(latency_ms)

    def count(self, code: str) -> None:
        with self._lock:
            self._counters[code] += 1

    def snapshot(self) -> dict[str, dict[str, float]]:
        """`{stage: {"p50", "p95", "count"}}` for every stage recorded so far."""
        with self._lock:
            samples = {stage: list(values) for stage, values in self._samples.items()}
        return {
            stage: {
                "p50": float(np.percentile(values, 50)),
                "p95": float(np.percentile(values, 95)),
                "count": float(len(values)),
            }
            for stage, values in samples.items()
        }

    def counters(self) -> dict[str, int]:
        with self._lock:
            return dict(self._counters)
