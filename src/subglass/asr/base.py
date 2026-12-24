"""Speech recognition seam."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from subglass.contracts.models import SpeechSegment, TranscriptSegment


@runtime_checkable
class ASRProvider(Protocol):
    """Turns the sound of a phrase into text. Whisper and Parakeet both have this shape.

    `warmup()` runs the model once before the first phrase, so a broken setup shows up at the start.
    """

    @property
    def model_id(self) -> str: ...

    def transcribe(self, segment: SpeechSegment, initial_prompt: str = "") -> TranscriptSegment: ...

    def warmup(self) -> None: ...
