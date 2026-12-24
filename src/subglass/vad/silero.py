"""Silero VAD v5 on ONNX Runtime, one thread, 512-sample frames."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

import numpy as np

from subglass.contracts.models import SAMPLE_RATE_HZ, Pcm

_CONTEXT_SAMPLES = 64


class SileroVadEngine(Protocol):
    """Tells how likely a frame is speech."""

    def score(self, pcm_f32: Pcm) -> float: ...
    def reset_state(self) -> None: ...


class OnnxSileroVad:
    """The real model. It remembers what it heard, so it needs every frame, in order."""

    def __init__(self, model_path: Path) -> None:
        import onnxruntime

        onnxruntime.disable_telemetry_events()  # Microsoft's Windows builds have it on by default
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        self._session = onnxruntime.InferenceSession(
            str(model_path), options, providers=["CPUExecutionProvider"]
        )
        self._rate = np.array(SAMPLE_RATE_HZ, dtype=np.int64)
        self.reset_state()

    def reset_state(self) -> None:
        """Forget everything that was heard."""
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._context = np.zeros(_CONTEXT_SAMPLES, dtype=np.float32)

    def score(self, pcm_f32: Pcm) -> float:
        """Every frame goes in with the last 64 samples of the one before it."""
        window = np.concatenate((self._context, pcm_f32))[np.newaxis, :]
        output, self._state = self._session.run(
            None, {"input": window, "state": self._state, "sr": self._rate}
        )
        self._context = pcm_f32[-_CONTEXT_SAMPLES:]
        return float(output.item())
