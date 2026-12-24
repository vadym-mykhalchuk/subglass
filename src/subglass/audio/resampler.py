"""Any device format -> 16 kHz mono float32 frames of exactly 512 samples."""

from __future__ import annotations

import numpy as np
import soxr

from subglass.contracts.models import FRAME_SAMPLES, SAMPLE_RATE_HZ, Pcm


class StreamingResampler:
    """Keeps the state of the filter and the samples that did not fill a frame yet."""

    def __init__(self, in_rate: int, channels: int) -> None:
        self._channels = channels
        self._stream = soxr.ResampleStream(in_rate, SAMPLE_RATE_HZ, 1, dtype="float32")
        self._pending: Pcm = np.empty(0, dtype=np.float32)

    def process(self, interleaved: Pcm) -> list[Pcm]:
        """Every frame that is complete now. The rest waits for the next chunk."""
        # Clean before resampling: one NaN would poison the filter state for good.
        clean = np.nan_to_num(interleaved, nan=0.0, posinf=1.0, neginf=-1.0)
        mono = clean.reshape(-1, self._channels).mean(axis=1, dtype=np.float32)
        resampled = np.clip(self._stream.resample_chunk(mono), -1.0, 1.0)
        self._pending = np.concatenate((self._pending, resampled.astype(np.float32)))
        # Copies, so that a small frame does not keep the whole chunk in memory.
        count = len(self._pending) // FRAME_SAMPLES
        frames = [
            self._pending[i * FRAME_SAMPLES : (i + 1) * FRAME_SAMPLES].copy() for i in range(count)
        ]
        self._pending = self._pending[count * FRAME_SAMPLES :]
        return frames
