"""Speech recognition seam."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from subglass.contracts.models import SpeechSegment, TranscriptSegment


@runtime_checkable
class ASRProvider(Protocol):
    @property
    def model_id(self) -> str: ...

    def transcribe(self, segment: SpeechSegment, initial_prompt: str = "") -> TranscriptSegment: ...

    def warmup(self) -> None: ...
