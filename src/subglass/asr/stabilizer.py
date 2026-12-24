"""Removes hard-cut word duplicates, Whisper hallucinations, and spoken noise."""

from __future__ import annotations

import re
from dataclasses import replace

from subglass.contracts.models import BoundaryReason, SpeechSegment, TranscriptSegment, WordTiming

_OVERLAP_WINDOW_MS = 256  # 192 ms of shared audio + 64 ms of timestamp jitter
_MAX_OVERLAP_WORDS = 3
_PROMPT_CHARS = 200
_MAX_STRIKES = 2
_DOUBTFUL_LOGPROB = -0.5

_PAUSE = r"(?:,|\.{3}|…)"
# Case matters: "UM" and "ER" are abbreviations, "um" and "Er" are not. "Uh-huh" is an answer.
_FILLER = re.compile(
    r"(?<!\w-)\b(?:[Uu]h*m+|[Uu]h+|[Ee]rm?|[Aa]h+|[Hh]mm+|Mm+(?:-\w*)?)(?!-?\w)"
    rf"(?:{_PAUSE}|\.)?\s*"
)
_ASIDE = re.compile(r",\s*(?:like|you know),\s*", re.IGNORECASE)
_EXPLAINING = re.compile(r",\s*I mean,\s*", re.IGNORECASE)
# People repeat these on purpose, so "no, no" and "very, very" stay.
_EMPHASIS = "again|bye|far|long|many|more|much|never|no|now|please|really|so|very|wait|yeah|yes"
_RESTART = re.compile(
    rf"\b(?!(?:{_EMPHASIS})\b)([a-z']+(?:\s[a-z']+)?){_PAUSE}\s+(?=\1\b)", re.IGNORECASE
)
_STUTTER = re.compile(r"\b(the|a|an|and|of|to|in|we|i|they|it|is)\s+(?=\1\b)", re.IGNORECASE)
# Whisper learned these from video credits and adds them over music and silence.
_CREDITS = re.compile(
    r"\s*\b(?:Thank(?:s| you)(?: so much| very much)? for watching|Спасибо за просмотр"
    r"|Дяку(?:ю|ємо) за перегляд|Продолжение следует|Редактор субтитров.*"
    r"|Субтитр[иы] (?:сделал|делал|создавал|подготовил|зробив|створив).*)[.!…]*$",
    re.I,
)


def clean_speech(text: str) -> str:
    """What the speaker meant to say: no fillers, false starts, or invented credits."""
    cleaned = _CREDITS.sub("", text)
    cleaned = _FILLER.sub("", cleaned)
    cleaned = _EXPLAINING.sub(", ", _ASIDE.sub(" ", cleaned))
    for pattern in (_RESTART, _STUTTER):
        cleaned = pattern.sub("", cleaned)
    cleaned = cleaned.strip(" ,")
    return cleaned[:1].upper() + cleaned[1:] if text[:1].isupper() else cleaned


def _normalise(word: WordTiming) -> str:
    """For comparing only: no punctuation and no capitals, but "C#" and "C++" stay different."""
    return re.sub(r"[^\w+#]", "", word.word).lower()


class AsrStabilizer:
    """Decides which recognised phrases are worth showing and what Whisper is told before the next.

    It remembers the end of the previous phrase for two reasons. A cut inside a long sentence makes
    the same words appear twice, and Whisper recognises a phrase better when it knows the context.
    """

    def __init__(self, domain_hint: str = "") -> None:
        self._hint = domain_hint
        self._history = ""
        self._language = ""
        self._strikes = 0
        self._last_text = ""
        self._previous_reason: BoundaryReason | None = None
        self._previous_tail: list[str] = []

    def set_hint(self, hint: str) -> None:
        """Another topic. The context goes away with the old one."""
        self._hint = hint
        self._history = ""

    @property
    def initial_prompt(self) -> str:
        """Recent context, or nothing after repeated hallucinations: it may be feeding them."""
        if self._strikes >= _MAX_STRIKES:
            return ""
        return f"{self._hint} {self._history}".strip()

    def process(
        self, segment: SpeechSegment, transcript: TranscriptSegment
    ) -> TranscriptSegment | None:
        """The cleaned transcript, or None when there is nothing worth showing."""
        if transcript.source_lang != self._language:  # a prompt in another language misleads
            self._language, self._history = transcript.source_lang, ""
        hallucinated = bool(transcript.text) and (
            transcript.no_speech_prob > 0.65
            or transcript.avg_logprob < -1.0
            or transcript.compression_ratio > 2.4
        )
        # A draft changes nothing in the memory below, because the finished phrase is still to come.
        if not transcript.is_final:
            return None if hallucinated else self._cleaned(transcript)

        # Remember how this phrase ended before any of the exits below.
        follows_hard_cut = self._previous_reason == "max_duration_hard_cap"
        previous_tail = self._previous_tail
        self._previous_reason, self._previous_tail = segment.boundary_reason, []
        if hallucinated:
            self._strikes += 1
            self._history = ""
            return None
        if not transcript.text:
            return None
        if follows_hard_cut:
            transcript = self._drop_repeated_words(segment, transcript, previous_tail)
            if not transcript.text:
                return None
        self._strikes = 0
        self._previous_tail = [_normalise(w) for w in transcript.words[-_MAX_OVERLAP_WORDS:]]
        doubtful = transcript.avg_logprob < _DOUBTFUL_LOGPROB
        # Over noise Whisper likes to repeat its last line.
        echo = doubtful and transcript.text == self._last_text
        self._last_text = transcript.text
        cleaned = None if echo else self._cleaned(transcript)
        if cleaned and not doubtful:  # a misheard phrase in the prompt comes back in later lines
            self._history = f"{self._history} {cleaned.text}".strip()[-_PROMPT_CHARS:]
        return cleaned

    @staticmethod
    def _cleaned(transcript: TranscriptSegment) -> TranscriptSegment | None:
        """None when nothing is left without the fillers."""
        text = clean_speech(transcript.text)
        return replace(transcript, text=text) if re.search(r"\w", text) else None

    @staticmethod
    def _drop_repeated_words(
        segment: SpeechSegment, transcript: TranscriptSegment, tail: list[str]
    ) -> TranscriptSegment:
        """Both parts of a hard cut hold the same 192 ms of sound, so a word may appear in both."""
        # Compare the last words before the cut with the first ones after it, three at most.
        limit = segment.start_ms + _OVERLAP_WINDOW_MS
        lead = [_normalise(w) for w in transcript.words if w.start_ms <= limit]
        for count in range(min(len(tail), len(lead)), 0, -1):
            if tail[-count:] == lead[:count]:
                words = transcript.words[count:]
                return replace(transcript, words=words, text="".join(w.word for w in words).strip())
        return transcript
