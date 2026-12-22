import numpy as np
import pytest

from subglass.audio.resampler import StreamingResampler


def feed(signal: np.ndarray, rate: int, channels: int, block: int) -> np.ndarray:
    resampler = StreamingResampler(rate, channels)
    interleaved = np.repeat(signal[:, None], channels, axis=1).ravel().astype(np.float32)
    step = block * channels
    out = [
        frame
        for i in range(0, len(interleaved), step)
        for frame in resampler.process(interleaved[i : i + step])
    ]
    assert all(f.shape == (512,) and f.dtype == np.float32 for f in out)
    return np.concatenate(out)


@pytest.mark.parametrize("rate", [44_100, 48_000, 96_000])
@pytest.mark.parametrize("channels", [2, 6])
def test_sine_survives_streaming(rate: int, channels: int) -> None:
    t = np.arange(rate * 2) / rate
    out = feed(0.5 * np.sin(2 * np.pi * 440 * t), rate, channels, block=rate // 100)
    assert 31_000 <= len(out) <= 32_000
    # Compare with an ideal 16 kHz sine: any gap or phase jump between blocks shows up here.
    body = out[2000:-2000]
    n = np.arange(len(body)) / 16_000
    basis = np.stack([np.sin(2 * np.pi * 440 * n), np.cos(2 * np.pi * 440 * n)], axis=1)
    fit, *_ = np.linalg.lstsq(basis, body, rcond=None)
    assert np.hypot(*fit) == pytest.approx(0.5, abs=0.005)
    assert np.abs(body - basis @ fit).max() < 0.01


def test_channels_are_averaged() -> None:
    resampler = StreamingResampler(16_000, 2)
    stereo = np.tile(np.array([0.8, 0.0], np.float32), 4096)
    out = np.concatenate(resampler.process(stereo))
    assert out[1000:].mean() == pytest.approx(0.4, abs=0.01)


def test_bad_samples_are_sanitised_and_do_not_stick() -> None:
    resampler = StreamingResampler(48_000, 1)
    bad = np.full(4800, 5.0, np.float32)
    bad[::100] = np.nan
    bad[1::100] = np.inf
    bad[2::100] = -np.inf
    first = resampler.process(bad)
    later = [f for _ in range(10) for f in resampler.process(np.zeros(4800, np.float32))]
    everything = np.concatenate(first + later)
    assert np.isfinite(everything).all()
    assert np.abs(everything).max() <= 1.0
    assert np.abs(later[-1]).max() < 1e-3
