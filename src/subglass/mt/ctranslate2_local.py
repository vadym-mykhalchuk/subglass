"""Local INT8 translation with CTranslate2 and plain sentencepiece (no torch at runtime)."""

from __future__ import annotations

import re
from itertools import groupby
from pathlib import Path

from subglass.contracts.models import SentinelStyle

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
# opus-mt damaged 7 of 27 `GLOSS00` tokens in a check on engineering sentences, and 0 of 27 `GL0`.
_SENTINEL = re.compile(r"GLOSS(\d+)")
_SHORT_SENTINEL = re.compile(r"\bGL ?(\d+)[а-яіїєґ]*\b", re.I)
# NLLB does not know these and writes "⁇" instead.
_NLLB_PUNCTUATION = str.maketrans("—–«»„“”’", '--"""""\'')
_DECIMAL = re.compile(r"(?<![\w.])(\d+)\.\s+(\d+)(?!\d)")


def repair_numbers(source: str, translated: str) -> str:
    """Join a split decimal only when this exact number appeared in the input."""
    numbers = set(re.findall(r"(?<!\w)\d+\.\d+(?!\d)", source))
    return _DECIMAL.sub(
        lambda m: f"{m[1]}.{m[2]}" if f"{m[1]}.{m[2]}" in numbers else m[0], translated
    )


# quickmt repeats itself on a few words ("the cache." -> "cache, cache."), but not on longer lines.
_SHORT_PIECES = 12

# opus-mt slips into Russian on short or unfinished sentences, so these cannot be generated.
_RUSSIAN_LETTERS = re.compile("[ыэёъ]", re.IGNORECASE)
_RUSSIAN_WORDS = [
    "более",
    "будет",
    "вот",
    "где",
    "его",
    "если",
    "есть",
    "еще",
    "здесь",
    "и",
    "из",
    "или",
    "имеет",
    "имею",
    "как",
    "когда",
    "конечно",
    "кто",
    "меня",
    "много",
    "можно",
    "но",
    "нужно",
    "однако",
    "они",
    "оно",
    "отсюда",
    "очень",
    "потом",
    "потому",
    "поэтому",
    "сделать",
    "сейчас",
    "также",
    "тебя",
    "тогда",
    "тоже",
    "только",
    "хорошо",
    "чего",
    "чтобы",
    "что",
]
# ISO 639-1 -> FLORES-200 codes used by NLLB.
_NLLB_CODES = {
    "bg": "bul_Cyrl",
    "cs": "ces_Latn",
    "de": "deu_Latn",
    "en": "eng_Latn",
    "es": "spa_Latn",
    "fr": "fra_Latn",
    "it": "ita_Latn",
    "ja": "jpn_Jpan",
    "ko": "kor_Hang",
    "lt": "lit_Latn",
    "nl": "nld_Latn",
    "pl": "pol_Latn",
    "pt": "por_Latn",
    "ro": "ron_Latn",
    "ru": "rus_Cyrl",
    "sk": "slk_Latn",
    "tr": "tur_Latn",
    "uk": "ukr_Cyrl",
    "zh": "zho_Hans",
}


class CTranslate2Translator:
    """Handles opus-mt and quickmt (`source.spm` + `target.spm`) and NLLB."""

    sentinel_style: SentinelStyle = "nmt_token"

    def __init__(self, model_dir: Path, threads: int = 2) -> None:
        import ctranslate2
        import sentencepiece

        self.provider_id = f"ctranslate2:{model_dir.name}"
        self._is_nllb = (model_dir / "sentencepiece.bpe.model").exists()
        self._beam_size = 1 if self._is_nllb else 4  # what fits the CPU latency budget
        names = ["sentencepiece.bpe.model"] * 2 if self._is_nllb else ["source.spm", "target.spm"]
        # Read here, because sentencepiece itself cannot open C:\Users\Олена\...
        self._source, self._target = (
            sentencepiece.SentencePieceProcessor(model_proto=(model_dir / name).read_bytes())
            for name in names
        )
        # Everything Russian that may not appear in a Ukrainian subtitle, in pieces of this model.
        words = [form for word in _RUSSIAN_WORDS for form in (word, word.capitalize())]
        self._not_ukrainian: list[list[str]] = self._target.encode(words, out_type=str)
        vocabulary = map(self._target.id_to_piece, range(self._target.get_piece_size()))
        self._not_ukrainian += [[p] for p in vocabulary if _RUSSIAN_LETTERS.search(p)]
        self._translator = ctranslate2.Translator(
            str(model_dir),
            device="cpu",
            compute_type="int8",
            inter_threads=1,
            intra_threads=threads,
        )

    def translate(self, text: str, source_lang: str, target_lang: str) -> str:
        """Translate a phrase sentence by sentence and repair what the models tend to bend."""
        # 1. Write the phrase in the way that the model knows.
        if self._is_nllb:
            text = text.translate(_NLLB_PUNCTUATION)
        else:
            text = _SENTINEL.sub(lambda m: f"GL{int(m[1])}", text)
        # 2. One sentence at a time: trained on single ones, the models tend to drop the second.
        sentences = [s for s in _SENTENCE_END.split(text) if s.strip()]
        if not sentences:
            return ""
        pieces = self._source.encode(sentences, out_type=str)
        prefix: list[str] = []
        if self._is_nllb:  # it serves many languages, so both have to be named
            source, target = _nllb_code(source_lang), _nllb_code(target_lang)
            pieces = [[source, *p] for p in pieces]
            prefix = [target]
        # 3. Translate. Short lines of quickmt need another setting, so they go separately.
        is_quickmt = target_lang == "ru" and not self._is_nllb
        results = []
        for short, group in groupby(pieces, lambda p: is_quickmt and len(p) <= _SHORT_PIECES):
            batch = [[*p, "</s>"] for p in group]
            results += self._translator.translate_batch(
                batch,
                target_prefix=[prefix] * len(batch) if prefix else None,
                beam_size=self._beam_size,
                max_decoding_length=256,
                no_repeat_ngram_size=3 if short else 0,
                suppress_sequences=self._not_ukrainian if target_lang == "uk" else None,
            )
        # 4. Join the sentences and repair numbers, apostrophes and stand-ins for terms.
        skip = 1 if self._is_nllb else 0  # the name of the language
        output = " ".join(self._target.decode(r.hypotheses[0][skip:]) for r in results).strip()
        output = repair_numbers(text, output)
        if target_lang == "uk":
            output = re.sub(r"(?<=[а-яіїєґ])['’] +(?=[а-яіїєґ])", "’", output, flags=re.I)
        if self._is_nllb:
            return output
        return _SHORT_SENTINEL.sub(lambda m: f"GLOSS{int(m[1]):02d}", output)


def _nllb_code(lang: str) -> str:
    try:
        return _NLLB_CODES[lang]
    except KeyError:
        raise ValueError(f"Language {lang!r} is not mapped to an NLLB code") from None
