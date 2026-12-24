"""WASAPI loopback capture on its own COM MTA thread."""

from __future__ import annotations

import ctypes
import queue
import sys
import threading
import time
from collections.abc import Callable
from typing import Literal, Protocol

import numpy as np

from subglass.audio.device_monitor import DeviceMonitor, watch_default_output
from subglass.audio.resampler import StreamingResampler
from subglass.contracts.models import (
    FRAME_MS,
    FRAME_SAMPLES,
    AudioFrame,
    HealthCallback,
    Pcm,
    PipelineHealthEvent,
    ignore_health,
    now_ms,
)

COINIT_MULTITHREADED = 0x0
# AUDCLNT_E_DEVICE_IN_USE and PortAudio's paDeviceUnavailable, which it maps the former to.
_EXCLUSIVE_CODES = (-2004287478, -9985)
_EXCLUSIVE_RETRY_S = 5.0
_ALIVE_CHECK_S = 0.5
_MAX_CATCH_UP_S = 1.0


class LoopbackStream(Protocol):
    """An open recording. Tests replace it, so they need no sound card."""

    rate: int
    channels: int
    device_id: str

    def is_alive(self) -> bool: ...
    def close(self) -> None: ...


StreamOpener = Callable[[str, Callable[[bytes], None]], LoopbackStream]


class _WasapiStream:
    """Records what Windows plays on one device. It never touches the microphone."""

    def __init__(self, device_id: str, on_audio: Callable[[bytes], None]) -> None:
        import pyaudiowpatch as pyaudio

        self._pa = pyaudio.PyAudio()  # re-created per stream: PortAudio caches the device list
        try:
            if device_id == "default":
                info = self._pa.get_default_wasapi_loopback()
            else:
                devices = self._pa.get_loopback_device_info_generator()
                info = next((d for d in devices if d["name"] == device_id), None)
                if info is None:
                    raise OSError(f"Loopback device not found: {device_id}")
            self.rate = int(info["defaultSampleRate"])
            self.channels = int(info["maxInputChannels"])
            self.device_id = str(info["name"])

            def callback(data: bytes, *_: object) -> tuple[None, int]:
                on_audio(data)
                return None, pyaudio.paContinue

            self._stream = self._pa.open(
                format=pyaudio.paFloat32,
                channels=self.channels,
                rate=self.rate,
                input=True,
                input_device_index=int(info["index"]),
                frames_per_buffer=self.rate // 100,  # 10 ms, well under the 40 ms watchdog
                stream_callback=callback,
            )
        except BaseException:
            self._pa.terminate()
            raise

    def is_alive(self) -> bool:
        return bool(self._stream.is_active())

    def close(self) -> None:
        try:
            self._stream.close()
        finally:
            self._pa.terminate()


class CaptureThread(threading.Thread):
    """Emits one AudioFrame per 32 ms, with synthetic silence while Windows plays nothing."""

    def __init__(
        self,
        emit: Callable[[AudioFrame], None],
        device_id: str = "default",
        watchdog_silence_ms: int = 40,
        health_callback: HealthCallback = ignore_health,
        open_stream: StreamOpener = _WasapiStream,
        watch_device: Callable[[Callable[[], None]], DeviceMonitor] = watch_default_output,
    ) -> None:
        super().__init__(name="CaptureThread", daemon=True)
        self.state: Literal["reconnecting", "listening", "error"] = "reconnecting"
        self.paused = threading.Event()
        self._emit_frame = emit
        self._device_id = device_id
        self._watchdog_s = watchdog_silence_ms / 1000
        self._health = health_callback
        self._open = open_stream
        self._watch_device = watch_device
        # `_stopping` ends the thread, `_reopen` only the current stream.
        self._stopping = threading.Event()
        self._reopen = threading.Event()
        self._seq = 0

    def stop(self) -> None:
        self._stopping.set()

    def run(self) -> None:
        """Join COM, watch for another default device, and record until `stop()`."""
        ole32 = ctypes.windll.ole32 if sys.platform == "win32" else None
        initialised = ole32 is not None and ole32.CoInitializeEx(None, COINIT_MULTITHREADED) >= 0
        monitor: DeviceMonitor | None = None
        try:
            if self._device_id == "default":
                try:
                    monitor = self._watch_device(self._reopen.set)
                except Exception as error:  # capture still works, only without auto-switching
                    self._report("warning", "DEVICE_MONITOR_FAILED", str(error))
            self._run_streams()
        finally:
            if monitor is not None:
                monitor.close()
                del monitor  # release the COM pointer before the apartment goes away
            if ole32 is not None and initialised:
                ole32.CoUninitialize()

    def _run_streams(self) -> None:
        """Open the device, record until it fails, then open it again with growing pauses."""
        backoff_s = 0.1
        reported = ""
        while not self._stopping.is_set():
            # PortAudio calls back on a thread of its own, so the sound comes through a queue.
            chunks: queue.SimpleQueue[bytes] = queue.SimpleQueue()
            self._reopen.clear()
            try:
                stream = self._open(self._device_id, chunks.put)
            except Exception as error:  # PortAudio raises OSError, LookupError and others
                exclusive = any(str(code) in str(error) for code in _EXCLUSIVE_CODES)
                code = "EXCLUSIVE_MODE_CONFLICT" if exclusive else "DEVICE_HOTSWAP"
                self.state = "error" if exclusive else "reconnecting"
                if code != reported:  # one event per outage, not one per retry
                    self._report("error" if exclusive else "warning", code, str(error))
                    reported = code
                self._stopping.wait(_EXCLUSIVE_RETRY_S if exclusive else backoff_s)
                backoff_s = min(backoff_s * 2, 5.0)
                continue
            self.state, reported = "listening", ""
            opened = time.monotonic()
            reason = "Playback device changed; reconnecting"
            try:
                try:
                    self._pump(stream, chunks)
                finally:
                    stream.close()
            except Exception as error:  # a lost device may fail in any call instead of just ending
                reason = str(error)
            if not self._stopping.is_set():
                self.state, reported = "reconnecting", "DEVICE_HOTSWAP"
                self._report("warning", reported, reason)
                # A stream that dies at once must keep backing off instead of spinning.
                backoff_s = 0.1 if time.monotonic() - opened > 5.0 else min(backoff_s * 2, 5.0)
                self._stopping.wait(backoff_s)

    def _pump(self, stream: LoopbackStream, chunks: queue.SimpleQueue[bytes]) -> None:
        """Turn what one stream sends into frames, and its gaps into frames of silence.

        Windows sends nothing at all while nothing plays, but only silence can end a phrase.
        """
        # `next_silence` is the moment when a gap in the sound becomes silence.
        resampler = StreamingResampler(stream.rate, stream.channels)
        silence = np.zeros(FRAME_SAMPLES, dtype=np.float32)
        next_silence = time.monotonic() + self._watchdog_s
        next_check = time.monotonic() + _ALIVE_CHECK_S
        while not (self._stopping.is_set() or self._reopen.is_set()):
            try:
                data = chunks.get(timeout=max(0.001, next_silence - time.monotonic()))
            except queue.Empty:
                data = b""
            now = time.monotonic()
            if data:
                frames = resampler.process(np.frombuffer(data, dtype=np.float32))
                self._emit(frames, stream.device_id)
                # Real sound moves that moment away.
                next_silence = now + self._watchdog_s
            if now - next_silence > _MAX_CATCH_UP_S:  # the computer was asleep
                next_silence = now
            while now >= next_silence:  # catches up when the OS timer wakes us late
                self._emit([silence], "synthetic_silence")
                next_silence += FRAME_MS / 1000
            if now >= next_check:
                # A stream can die without any error.
                if not stream.is_alive():
                    return
                next_check = now + _ALIVE_CHECK_S

    def _emit(self, frames: list[Pcm], device_id: str) -> None:
        """Number the frames and give each the time when its sound was playing."""
        if self.paused.is_set():
            return
        start = now_ms() - FRAME_MS * len(frames)
        for i, pcm in enumerate(frames):
            self._emit_frame(AudioFrame(self._seq, start + i * FRAME_MS, pcm, device_id))
            self._seq += 1

    def _report(self, severity: Literal["warning", "error"], code: str, message: str) -> None:
        self._health(PipelineHealthEvent("capture", severity, code, message))
