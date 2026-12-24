import subprocess
import sys
import threading
import time
from collections.abc import Callable
from types import SimpleNamespace

import numpy as np
import pytest

from subglass.audio.capture import CaptureThread
from subglass.contracts.models import AudioFrame

SPEECH = np.full(480 * 2, 0.5, np.float32).tobytes()  # 10 ms of 48 kHz stereo


class FakeStream:
    rate, channels, device_id = 48_000, 2, "speakers"

    def __init__(self, on_audio: Callable[[bytes], None]) -> None:
        self.on_audio = on_audio
        self.alive = True
        self.closed = False

    def is_alive(self) -> bool:
        return self.alive

    def close(self) -> None:
        self.closed = True


class Rig:
    """A capture thread wired to fake devices."""

    def __init__(self, errors: tuple[Exception, ...] = ()) -> None:
        self.errors = list(errors)
        self.streams: list[FakeStream] = []
        self.frames: list[tuple[float, AudioFrame]] = []
        self.events: list = []
        self.change_device: Callable[[], None] = lambda: None
        self.monitor_closed = False
        self.thread = CaptureThread(
            emit=lambda frame: self.frames.append((time.monotonic(), frame)),
            health_callback=self.events.append,
            open_stream=self.open,
            watch_device=self.watch,
        )

    def open(self, _device_id: str, on_audio: Callable[[bytes], None]) -> FakeStream:
        if self.errors:
            raise self.errors.pop(0)
        self.streams.append(FakeStream(on_audio))
        return self.streams[-1]

    def watch(self, on_change: Callable[[], None]) -> Rig:
        self.change_device = on_change
        return self

    def close(self) -> None:
        self.monitor_closed = True

    def __enter__(self) -> Rig:
        self.thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.thread.stop()
        self.thread.join(2)
        assert not self.thread.is_alive()

    def wait(self, condition: Callable[[], bool]) -> None:
        deadline = time.monotonic() + 3
        while not condition():
            assert time.monotonic() < deadline, "timed out"
            time.sleep(0.002)


def test_silence_watchdog_keeps_the_frame_clock_running() -> None:
    with Rig() as rig:
        rig.wait(lambda: bool(rig.streams))
        for _ in range(20):
            rig.streams[0].on_audio(SPEECH)
            time.sleep(0.01)
        stalled = time.monotonic()
        time.sleep(0.6)
    silent = [(t, f) for t, f in rig.frames if f.source_device_id == "synthetic_silence"]
    after = [(t, f) for t, f in silent if t >= stalled]
    assert any(f.source_device_id == "speakers" for _, f in rig.frames)
    assert 0.02 <= after[0][0] - stalled <= 0.10  # 40-72 ms plus scheduler slack
    assert 14 <= len(after) <= 20  # ~32 ms cadence over 600 ms
    assert all(not f.pcm_f32.any() for _, f in after)
    sequence = [f.seq_id for _, f in rig.frames]
    assert sequence == list(range(len(sequence)))
    assert rig.streams[0].closed and rig.monitor_closed


def test_hours_of_sleep_are_not_filled_with_silence(monkeypatch: pytest.MonkeyPatch) -> None:
    slept_s = [0.0]
    clock = SimpleNamespace(monotonic=lambda: time.monotonic() + slept_s[0])
    monkeypatch.setattr("subglass.audio.capture.time", clock)
    with Rig() as rig:
        rig.wait(lambda: len(rig.frames) > 2)
        before = len(rig.frames)
        slept_s[0] = 9 * 3600
        time.sleep(0.3)
        assert 5 <= len(rig.frames) - before <= 15


def test_device_change_reopens_the_stream() -> None:
    with Rig() as rig:
        rig.wait(lambda: rig.thread.state == "listening")
        rig.change_device()
        rig.wait(lambda: len(rig.streams) == 2 and rig.thread.state == "listening")
        assert rig.streams[0].closed
        assert [e.code for e in rig.events] == ["DEVICE_HOTSWAP"]


def test_dead_stream_is_replaced() -> None:
    with Rig() as rig:
        rig.wait(lambda: bool(rig.streams))
        rig.streams[0].alive = False
        rig.wait(lambda: len(rig.streams) == 2)


@pytest.mark.parametrize("call", ["is_alive", "close"])
def test_failing_device_is_reopened(call: str) -> None:
    def fail() -> None:
        raise OSError("Stream closed")

    with Rig() as rig:
        rig.wait(lambda: bool(rig.streams))
        setattr(rig.streams[0], call, fail)
        rig.streams[0].alive = False
        rig.wait(lambda: len(rig.streams) == 2 and rig.thread.state == "listening")
        assert [(e.code, e.message) for e in rig.events] == [("DEVICE_HOTSWAP", "Stream closed")]


def test_open_errors_are_retried_and_reported_once() -> None:
    with Rig(errors=(OSError("no device"), OSError("no device"))) as rig:
        rig.wait(lambda: rig.thread.state == "listening")
        assert [e.code for e in rig.events] == ["DEVICE_HOTSWAP"]


@pytest.mark.parametrize("code", [-2004287478, -9985])
def test_exclusive_mode_conflict(code: int, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("subglass.audio.capture._EXCLUSIVE_RETRY_S", 0.2)
    with Rig(errors=(OSError(code, "device unavailable"),)) as rig:
        rig.wait(lambda: rig.thread.state == "error")
        rig.wait(lambda: rig.thread.state == "listening")
        (event,) = rig.events
        assert (event.code, event.severity) == ("EXCLUSIVE_MODE_CONFLICT", "error")


def test_pause_stops_frames() -> None:
    with Rig() as rig:
        rig.wait(lambda: len(rig.frames) > 2)
        rig.thread.paused.set()
        time.sleep(0.05)
        count = len(rig.frames)
        time.sleep(0.15)
        assert len(rig.frames) == count
        rig.thread.paused.clear()
        rig.wait(lambda: len(rig.frames) > count)


def test_broken_device_monitor_does_not_stop_capture() -> None:
    rig = Rig()

    def broken(_on_change: Callable[[], None]) -> Rig:
        raise OSError("no COM")

    rig.thread._watch_device = broken
    with rig:
        rig.wait(lambda: bool(rig.frames))
    assert [e.code for e in rig.events] == ["DEVICE_MONITOR_FAILED"]


@pytest.mark.windows_only
@pytest.mark.skipif(sys.platform != "win32", reason="needs COM")
def test_com_apartment_is_mta_and_always_released(monkeypatch: pytest.MonkeyPatch) -> None:
    import ctypes

    calls: list[object] = []
    ole32 = ctypes.windll.ole32

    class Spy:
        def CoInitializeEx(self, reserved: None, flags: int) -> int:
            calls.append(("init", flags, threading.current_thread().name))
            return ole32.CoInitializeEx(reserved, flags)

        def CoUninitialize(self) -> None:
            calls.append(("uninit", threading.current_thread().name))
            ole32.CoUninitialize()

    monkeypatch.setattr("subglass.audio.capture.ctypes.windll.ole32", Spy())
    rig = Rig()

    def explode() -> None:
        raise RuntimeError("stream loop failed")

    rig.thread._run_streams = explode  # type: ignore[method-assign]
    monkeypatch.setattr(threading, "excepthook", lambda _args: None)
    with rig:
        rig.thread.join(2)
    assert calls == [("init", 0, "CaptureThread"), ("uninit", "CaptureThread")]


@pytest.mark.windows_only
@pytest.mark.skipif(sys.platform != "win32", reason="needs COM")
def test_real_device_monitor_registers_and_unregisters() -> None:
    from subglass.audio.device_monitor import watch_default_output

    errors: list[BaseException] = []

    def work() -> None:
        import ctypes

        ctypes.windll.ole32.CoInitializeEx(None, 0)
        try:
            watch_default_output(lambda: None).close()
        except BaseException as error:
            errors.append(error)
        finally:
            ctypes.windll.ole32.CoUninitialize()

    thread = threading.Thread(target=work)
    thread.start()
    thread.join(5)
    assert errors == []


@pytest.mark.windows_only
@pytest.mark.skipif(sys.platform != "win32", reason="needs COM")
def test_device_monitor_leaves_com_of_the_main_thread_alone() -> None:
    script = """
import atexit, ctypes, os, threading
from subglass.audio.device_monitor import watch_default_output

ole32 = ctypes.windll.ole32

def check():  # registered before comtypes loads, so it runs after the comtypes handler
    kind, qualifier = ctypes.c_int(), ctypes.c_int()
    if ole32.CoGetApartmentType(ctypes.byref(kind), ctypes.byref(qualifier)):
        os._exit(3)

def work():
    ole32.CoInitializeEx(None, 0)
    watch_default_output(lambda: None).close()
    ole32.CoUninitialize()

atexit.register(check)
ole32.CoInitializeEx(None, 2)  # as Qt does
thread = threading.Thread(target=work)
thread.start()
thread.join()
"""
    assert subprocess.run([sys.executable, "-c", script], timeout=30).returncode == 0
