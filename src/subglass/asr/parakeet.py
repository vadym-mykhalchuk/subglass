"""NVIDIA Parakeet TDT on the CPU: faster drafts than Whisper, but no topic hints and no Russian."""

from __future__ import annotations

import time
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np
import psutil

from subglass.contracts.models import (
    SAMPLE_RATE_HZ,
    Pcm,
    SpeechSegment,
    TranscriptSegment,
    WordTiming,
)

_FFT, _WINDOW, _HOP, _MELS = 512, 400, 160, 128
_FRAME_MS = 80  # the encoder keeps every eighth 10 ms step
_MAX_TOKENS_PER_FRAME = 10  # a model that never moves on would hang the pipeline
# Its scores are closer to zero than Whisper's, on whose scale SubGlass marks and drops doubtful
# lines. Phrases below -0.35 had lost half of their words in noise, clear speech stays above -0.2.
_SCORE_SCALE = 2.0


@cache
def _filters() -> Any:
    """The table that turns 257 sound frequencies into 128 bands, computed once."""
    from faster_whisper.feature_extractor import FeatureExtractor

    return FeatureExtractor.get_mel_filters(SAMPLE_RATE_HZ, _FFT, _MELS)


def features(audio: Pcm) -> Any:
    """The log-mel picture `(1, 128, frames)` that NVIDIA's NeMo computes for this model."""
    # Raise the high sounds, which are quiet but tell the consonants apart.
    sharpened = np.append(audio[:1], audio[1:] - 0.97 * audio[:-1])
    # Cut the sound into pieces of 25 ms, a new one every 10 ms.
    padded = np.pad(sharpened, _FFT // 2, mode="reflect")
    frames = np.lib.stride_tricks.sliding_window_view(padded, _FFT)[::_HOP][: len(audio) // _HOP]
    window = np.pad(np.hanning(_WINDOW), (_FFT - _WINDOW) // 2)
    # How loud every frequency is in each piece, on the scale of human hearing.
    power = np.abs(np.fft.rfft(frames * window)) ** 2
    mel = np.log(_filters() @ power.T + 2.0**-24)
    # The same level for a quiet and a loud speaker.
    mel -= mel.mean(axis=1, keepdims=True)
    mel /= mel.std(axis=1, ddof=1, keepdims=True) + 1e-5
    return mel[None].astype(np.float32)


def _load_session(path: Path) -> Any:
    """The real loader of one network. Tests pass their own, so they need no weights."""
    import onnxruntime

    onnxruntime.disable_telemetry_events()  # Microsoft's Windows builds have it on by default
    options = onnxruntime.SessionOptions()
    # Six threads take a quarter less time than four and no more work. Two cores stay free.
    options.intra_op_num_threads = min(6, max(1, (psutil.cpu_count(logical=False) or 3) - 2))
    # Threads that spin while they wait would keep the processor busy between phrases.
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    options.log_severity_level = 3
    return onnxruntime.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])


class ParakeetProvider:
    """Three networks that work together.

    The encoder listens to the whole phrase at once. Then, moment by moment, the joiner compares
    what the encoder heard with what the decoder expects after the words so far. It picks the next
    piece of a word, or nothing.
    """

    def __init__(self, model: Path, source_lang: str, load_session: Any = _load_session) -> None:
        from onnxruntime import RunOptions

        self._model_id = model.name
        self._source_lang = source_lang
        self._encoder, self._decoder, self._joiner = (
            load_session(model / f"{part}.int8.onnx") for part in ("encoder", "decoder", "joiner")
        )
        self._decoder_inputs = [entry.name for entry in self._decoder.get_inputs()]
        # The encoder keeps its working memory from draft to draft: asking Windows for it every time
        # costs a fifth more processor time. After a finished phrase it gives back about 180 MB.
        self._give_back = RunOptions()
        self._give_back.add_run_config_entry("memory.enable_memory_arena_shrinkage", "cpu:0")
        lines = (model / "tokens.txt").read_text(encoding="utf-8").splitlines()
        self._tokens = [line.rsplit(" ", 1)[0] for line in lines]

    @property
    def model_id(self) -> str:
        return self._model_id

    def warmup(self) -> None:
        self._decode(np.zeros(SAMPLE_RATE_HZ, dtype=np.float32))

    def _predict(self, token: int, state: list[Any]) -> tuple[Any, list[Any]]:
        """What the decoder expects after `token`, and its memory for the next call."""
        values = [np.array([[token]], np.int32), np.array([1], np.int32), *state]
        feeds = dict(zip(self._decoder_inputs, values, strict=True))
        output, _length, *state = self._decoder.run(None, feeds)
        return output, state

    def _decode(self, audio: Pcm, draft: bool = False) -> tuple[list[tuple[int, int]], list[float]]:
        """`(token, frame)` pairs and the log probability of each."""
        # Listen to the whole phrase at once.
        picture = features(audio)
        length = np.array([picture.shape[2]], np.int64)
        encoded, _lengths = self._encoder.run(
            None, {"audio_signal": picture, "length": length}, None if draft else self._give_back
        )
        blank = len(self._tokens) - 1
        zeros = np.zeros((2, 1, 640), np.float32)
        # Then go through it moment by moment. `blank` stands for "no piece of a word here".
        predicted, state = self._predict(blank, [zeros, zeros])
        found: list[tuple[int, int]] = []
        scores: list[float] = []
        frame = here = 0
        while frame < encoded.shape[2]:
            inputs = {
                "encoder_outputs": encoded[:, :, frame : frame + 1],
                "decoder_outputs": predicted,
            }
            logits = self._joiner.run(None, inputs)[0].ravel()
            words, steps = logits[: blank + 1], logits[blank + 1 :]
            # shortcut: the topic does nothing here, so the panel greys it out; raise the scores of
            # its terms before this argmax ("word boosting") once more checked talks can prove it.
            token, step = int(words.argmax()), int(steps.argmax())
            if token != blank:
                found.append((token, frame))
                scores.append(float(words[token] - np.logaddexp.reduce(words)))
                predicted, state = self._predict(token, state)
                here += 1
            # The model also says how many frames to skip. Zero: one more piece in the same frame.
            if step == 0 and (token == blank or here >= _MAX_TOKENS_PER_FRAME):
                step = 1
            if step:
                here = 0
            frame += step
        return found, scores

    def transcribe(self, segment: SpeechSegment, initial_prompt: str = "") -> TranscriptSegment:
        """Recognise one phrase and join the pieces into words with their times."""
        started = time.perf_counter()
        found, scores = self._decode(segment.audio_f32, draft=segment.is_partial)
        words: list[WordTiming] = []
        for (token, frame), score in zip(found, scores, strict=True):
            # The model marks the beginning of a word with this sign.
            piece = self._tokens[token].replace("▁", " ")
            if piece.startswith("<"):  # a service token, such as the one for unknown letters
                continue
            start = segment.start_ms + frame * _FRAME_MS
            # No space in front: it goes on with the last word.
            if words and not piece.startswith(" "):
                last = words.pop()
                piece, start, score = last.word + piece, last.start_ms, min(last.probability, score)
            words.append(
                WordTiming(piece, start, segment.start_ms + (frame + 1) * _FRAME_MS, score)
            )
        words = [
            WordTiming(w.word, w.start_ms, w.end_ms, float(np.exp(w.probability))) for w in words
        ]
        return TranscriptSegment(
            segment_id=segment.segment_id,
            utterance_id=segment.utterance_id,
            revision=segment.revision,
            segment_end_ms=segment.end_ms,
            is_final=not segment.is_partial,
            source_lang=self._source_lang,
            text="".join(word.word for word in words).strip(),
            words=words,
            asr_latency_ms=(time.perf_counter() - started) * 1000,
            avg_logprob=_SCORE_SCALE * float(np.mean(scores)) if scores else 0.0,
            no_speech_prob=0.0 if words else 1.0,
            compression_ratio=1.0,
        )
