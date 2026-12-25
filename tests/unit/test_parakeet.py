from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from subglass.asr.base import ASRProvider
from subglass.asr.parakeet import ParakeetProvider, features, split_into_pieces
from subglass.asr.topics import TOPIC_HINTS, topic_terms
from subglass.config.loader import asset_path
from subglass.contracts.models import SpeechSegment
from subglass.glossary.loader import LocalJsonGlossaryRepository

TOKENS = ["<unk>", "▁We", "▁clear", "ed", "▁cache"]
TOKENS += ["▁D", "▁Do", "ck", "er", "cker", "g", "▁", *"Docker", "<blk>"]
BLANK = len(TOKENS) - 1
FRAMES = 12


class FakeSessions:
    """The joiner follows `script`: frame -> what it says there, one `(token, step)` per call.

    `rival` is a piece that it finds a little less likely every time. The English model has
    `steps=False`: it never says how far to go.
    """

    def __init__(
        self,
        script: dict[int, list[tuple[int, int]]],
        rival: int | None = None,
        steps: bool = True,
    ) -> None:
        self.rival, self.steps = rival, steps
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
        if self.rival is not None:
            logits[self.rival] = -1.0
        logits[[token, len(TOKENS) + step]] = 0.0
        return [logits[: None if self.steps else len(TOKENS)].reshape(1, 1, 1, -1)]


def provider(
    tmp_path: Path, script: dict[int, list[tuple[int, int]]], steps: bool = True
) -> ParakeetProvider:
    lines = [f"{token} {number}" for number, token in enumerate(TOKENS)]
    (tmp_path / "tokens.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return ParakeetProvider(tmp_path, "en", load_session=FakeSessions(script, steps=steps))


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
    result = asr.transcribe(speech(), "a hint without terms")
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


def test_the_english_model_goes_on_after_each_silence(tmp_path: Path) -> None:
    script = {0: [(1, 0)], 2: [(2, 0), (3, 0)], 11: [(4, 0)]}
    result = provider(tmp_path, script, steps=False).transcribe(speech())
    assert result.text == "We cleared cache"
    assert [w.start_ms for w in result.words] == [1000, 1160, 1880]


def test_a_term_is_split_the_way_the_model_writes_it() -> None:
    vocabulary = {token: number for number, token in enumerate(TOKENS)}
    pieces = [TOKENS[piece] for piece in split_into_pieces("Docker", vocabulary)]
    assert pieces == ["▁Do", "cker"]
    assert split_into_pieces("C++", vocabulary) == []  # no such letters


@pytest.mark.parametrize(
    ("prompt", "after_do", "text"),
    [
        ("IT talk: Dogs bark.", "g", "Docker"),
        ("Dogs bark.", "g", "Dog"),  # the topic is "General"
        ("IT talk:", "<blk>", "Do"),  # silence stays silence
    ],
)
def test_the_topic_helps_its_terms(tmp_path: Path, prompt: str, after_do: str, text: str) -> None:
    lines = [f"{token} {number}" for number, token in enumerate(TOKENS)]
    (tmp_path / "tokens.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    script = {0: [(TOKENS.index("▁Do"), 1)], 1: [(TOKENS.index(after_do), 1)]}
    sessions = FakeSessions(script, rival=TOKENS.index("cker"))
    topics = {"IT talk:": ["Docker", "C++"]}
    result = ParakeetProvider(tmp_path, "en", sessions, topics).transcribe(speech(), prompt)
    assert result.text == text
    if text == "Docker":  # the line still looks as doubtful as it sounded
        assert result.words[0].probability < 0.3


def test_every_topic_has_its_part_of_the_glossary() -> None:
    glossary = LocalJsonGlossaryRepository([asset_path("assets/glossaries/en_it_core.json")])
    terms = topic_terms(glossary.entries().values())
    assert set(terms) == {hint for hint in TOPIC_HINTS.values() if hint}
    software = set(terms[TOPIC_HINTS["software"]])
    assert "unikernel" in software and "commit" not in software  # people commit crimes too
    assert "Kubernetes" in terms[TOPIC_HINTS["devops"]]
    assert "Kubernetes" not in terms[TOPIC_HINTS["frontend"]]
    assert all(len(part) > 300 and software.issuperset(part) for part in terms.values())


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
