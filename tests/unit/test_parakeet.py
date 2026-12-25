from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from subglass.asr.base import ASRProvider
from subglass.asr.parakeet import ParakeetProvider, features
from subglass.contracts.models import SpeechSegment

TOKENS = ["<unk>", "▁We", "▁clear", "ed", "▁cache", "<blk>"]
BLANK = len(TOKENS) - 1
FRAMES = 12


class FakeSessions:
    """The joiner follows `script`: frame -> what it says there, one `(token, step)` per call."""

    def __init__(self, script: dict[int, list[tuple[int, int]]]) -> None:
        self.script = {frame: list(steps) for frame, steps in script.items()}
        self.spoken: list[int] = []
        self.gave_back: list[bool] = []

    def __call__(self, path: Path) -> Any:
        run = getattr(self, path.name.split(".")[0])
        names = [SimpleNamespace(name=name) for name in ("targets", "length", "h", "c")]
        return SimpleNamespace(run=run, get_inputs=lambda: names)

    def encoder(self, _names: None, feeds: dict[str, Any], options: Any) -> list[Any]:
        self.gave_back.append(options is not None)
        assert feeds["audio_signal"].shape == (1, 128, feeds["length"][0])
        return [np.arange(FRAMES, dtype=np.float32).reshape(1, 1, FRAMES), None]

    def decoder(self, _names: None, feeds: dict[str, Any]) -> list[Any]:
        self.spoken.append(int(feeds["targets"].item()))
        return [np.zeros((1, 640, 1)), None, feeds["h"], feeds["c"]]

    def joiner(self, _names: None, feeds: dict[str, Any]) -> list[Any]:
        left = self.script.get(int(feeds["encoder_outputs"].item()), [])
        token, step = left.pop(0) if left else (BLANK, 1)
        logits = np.full(len(TOKENS) + 5, -20.0)
        logits[[token, len(TOKENS) + step]] = 0.0
        return [logits.reshape(1, 1, 1, -1)]


def provider(tmp_path: Path, script: dict[int, list[tuple[int, int]]]) -> ParakeetProvider:
    lines = [f"{token} {number}" for number, token in enumerate(TOKENS)]
    (tmp_path / "tokens.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return ParakeetProvider(tmp_path, "en", load_session=FakeSessions(script))


def speech(partial: bool = False) -> SpeechSegment:
    reason = "interim_cadence" if partial else "vad_silence"
    return SpeechSegment("s", "u", 3, 1000, 2000, np.zeros(16000, np.float32), partial, reason)


def test_words_and_their_times(tmp_path: Path) -> None:
    # Two pieces on one frame, a silent frame that asks for no step, and an unknown letter.
    asr = provider(
        tmp_path,
        {0: [(1, 2)], 2: [(2, 0), (3, 3)], 5: [(BLANK, 0)], 6: [(0, 1)], 7: [(4, 4)]},
    )
    assert isinstance(asr, ASRProvider)
    result = asr.transcribe(speech(), "a hint that this model cannot use")
    assert result.text == "We cleared cache"
    assert [(w.word, w.start_ms, w.end_ms) for w in result.words] == [
        (" We", 1000, 1080),
        (" cleared", 1160, 1240),
        (" cache", 1560, 1640),
    ]
    assert (result.utterance_id, result.revision, result.segment_end_ms) == ("u", 3, 2000)
    assert result.is_final and result.source_lang == "en"
    assert result.avg_logprob == pytest.approx(0, abs=1e-3) and result.no_speech_prob == 0
    assert not asr.transcribe(speech(partial=True)).is_final


def test_memory_goes_back_after_a_finished_phrase_only(tmp_path: Path) -> None:
    sessions = FakeSessions({})
    (tmp_path / "tokens.txt").write_text("<blk> 0\n", encoding="utf-8")
    asr = ParakeetProvider(tmp_path, "en", load_session=sessions)
    for partial in (True, True, False):
        asr.transcribe(speech(partial))
    assert sessions.gave_back == [False, False, True]


def test_silence_gives_no_words(tmp_path: Path) -> None:
    result = provider(tmp_path, {}).transcribe(speech())
    assert (result.text, result.words, result.no_speech_prob) == ("", [], 1.0)


def test_a_stuck_model_still_ends(tmp_path: Path) -> None:
    asr = provider(tmp_path, {frame: [(1, 0)] * 1000 for frame in range(FRAMES)})
    assert len(asr.transcribe(speech()).words) == 10 * FRAMES


def test_features_are_levelled_per_band() -> None:
    noise = np.random.default_rng(0).normal(0, 0.1, 16080).astype(np.float32)
    picture = features(noise)
    assert picture.shape == (1, 128, 100) and picture.dtype == np.float32
    assert np.allclose(picture.mean(axis=2), 0, atol=1e-4)
    assert np.allclose(picture.std(axis=2, ddof=1), 1, atol=1e-2)
    assert np.isfinite(features(np.zeros(5120, np.float32))).all()
