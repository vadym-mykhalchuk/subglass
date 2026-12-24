"""Bounded inter-thread queues, each with its own overflow policy.

`None` marks the end of the stream and is never dropped.
"""

from __future__ import annotations

import queue
import threading
import time
from collections import deque
from collections.abc import Callable

from subglass.contracts.models import (
    AudioFrame,
    HealthCallback,
    PipelineHealthEvent,
    SpeechSegment,
    TranscriptSegment,
    TranslationSegment,
    ignore_health,
)


class _PolicyQueue[T]:
    """Never makes the thread that fills it wait.

    When it is full, something has to go. Subclasses choose what in the three hooks below.
    """

    maxsize = 32

    def __init__(self, health_callback: HealthCallback = ignore_health) -> None:
        self._items: deque[T | None] = deque()
        self._ready = threading.Condition()
        self._health = health_callback

    def qsize(self) -> int:
        with self._ready:
            return len(self._items)

    def put(self, item: T | None) -> None:
        """Never blocks: the policy decides what to drop."""
        with self._ready:
            event = None
            if item is None or self._admit(item):
                if item is not None and len(self._items) >= self.maxsize:
                    event = self._make_room()
                self._items.append(item)
                self._ready.notify()
        if event is not None:
            self._health(event)

    def get(self, timeout: float | None = None) -> T | None:
        """Raises queue.Empty when nothing arrives within `timeout` seconds."""
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._ready:
            while not self._items:
                left = None if deadline is None else deadline - time.monotonic()
                if left is not None and left <= 0:
                    raise queue.Empty
                self._ready.wait(left)
            return self._take()

    # The hooks below run with the lock held.

    def _admit(self, item: T) -> bool:
        """Is the new item worth keeping at all?"""
        return True

    def _make_room(self) -> PipelineHealthEvent | None:
        """Drop something. If an event comes back, it is reported."""
        self._evict(lambda _item: True)
        return None

    def _take(self) -> T | None:
        """Hand out the next item."""
        return self._items.popleft()

    def _evict(self, wanted: Callable[[T], bool]) -> bool:
        """Drop the oldest item that matches."""
        for i, item in enumerate(self._items):
            if item is not None and wanted(item):
                del self._items[i]
                return True
        return False


class AudioFrameQueue(_PolicyQueue[AudioFrame]):
    """Three seconds of sound. The oldest frame goes first: a gap is better than a growing delay."""

    maxsize = 100

    def _make_room(self) -> PipelineHealthEvent:
        self._evict(lambda _frame: True)
        return PipelineHealthEvent(
            "capture",
            "warning",
            "AUDIO_QUEUE_DROP",
            "Speech detection is behind; dropped the oldest audio frame",
            {"queue_depth": len(self._items)},
        )


class VadSegmentQueue(_PolicyQueue[SpeechSegment]):
    """Phrases for the recogniser, the slowest part. Drafts go first, finished phrases last."""

    maxsize = 16
    _HIGH, _LOW = 8, 4

    def __init__(self, health_callback: HealthCallback = ignore_health) -> None:
        super().__init__(health_callback)
        self._partials_blocked = False

    def _admit(self, item: SpeechSegment) -> bool:
        # A newer revision contains all the audio of the partials before it.
        while self._evict(lambda s: s.is_partial and s.utterance_id == item.utterance_id):
            pass
        if len(self._items) > self._HIGH:
            self._partials_blocked = True
        elif len(self._items) <= self._LOW:
            self._partials_blocked = False
        return not (item.is_partial and self._partials_blocked)

    def _make_room(self) -> PipelineHealthEvent:
        self._evict(lambda s: s.is_partial) or self._evict(lambda _s: True)
        return PipelineHealthEvent(
            "vad",
            "warning",
            "VAD_QUEUE_DROP",
            "Speech recognition is behind; dropped the oldest segment",
            {"queue_depth": len(self._items)},
        )


class _RevisionQueue[T: (TranscriptSegment, TranslationSegment)](_PolicyQueue[T]):
    """Texts that come in versions. Only the newest version of a phrase is worth the work."""

    def _admit(self, item: T) -> bool:
        # A newer revision supersedes drafts that have not reached this worker.
        while self._evict(lambda t: not t.is_final and t.utterance_id == item.utterance_id):
            pass
        # A draft must never displace a final when the consumer stalls.
        return (
            item.is_final
            or len(self._items) < self.maxsize
            or any(t is not None and not t.is_final for t in self._items)
        )

    def _make_room(self) -> None:
        self._evict(lambda t: not t.is_final) or self._evict(lambda _t: True)


class TranscriptQueue(_RevisionQueue[TranscriptSegment]):
    """Text for the translator. When too much waits, the drafts are skipped."""

    _BACKLOG = 16

    def _take(self) -> TranscriptSegment | None:
        while len(self._items) > self._BACKLOG and self._evict(lambda t: not t.is_final):
            pass
        return self._items.popleft()


class RenderQueue(_RevisionQueue[TranslationSegment]):
    """Subtitles for the UI, which empties it thirty times a second."""

    pass
