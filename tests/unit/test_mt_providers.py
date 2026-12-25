import io
import json
import re
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
import sentencepiece

from subglass.config.loader import asset_path
from subglass.config.models_store import (
    OPUS_EN_UK,
    QUICKMT_EN_RU,
    ModelMissingError,
    ModelsStore,
    mt_model_id,
)
from subglass.contracts.models import PipelineHealthEvent
from subglass.glossary.loader import LocalJsonGlossaryRepository
from subglass.mt import cloud_api
from subglass.mt.base import IdentityTranslationProvider, TranslationProvider
from subglass.mt.cloud_api import DeepLTranslator, MissingApiKeyError, OpenAICompatibleTranslator
from subglass.mt.ctranslate2_local import CTranslate2Translator
from subglass.mt.service import GlossaryTranslationService
from tests.conftest import transcript


@pytest.fixture
def keys(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    stored = {"deepl_api_key": "secret:fx", "openai_api_key": "sk-1"}
    monkeypatch.setattr(cloud_api, "get_secret", stored.get)
    return stored


def test_local_provider_needs_neither_torch_nor_transformers() -> None:
    code = (
        "import sys; sys.modules['torch'] = sys.modules['transformers'] = None\n"
        "import subglass.mt.ctranslate2_local, ctranslate2, sentencepiece"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def test_deepl_request(keys: dict[str, str]) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"translations": [{"text": "готово"}]})

    provider = DeepLTranslator(2500, httpx.MockTransport(handler))
    assert isinstance(provider, TranslationProvider)
    assert provider.translate('<keep id="0">C++</keep>', "en", "uk") == "готово"
    assert str(seen[0].url) == "https://api-free.deepl.com/v2/translate"
    assert seen[0].headers["Authorization"] == "DeepL-Auth-Key secret:fx"
    body = json.loads(seen[0].content)
    assert (body["source_lang"], body["target_lang"]) == ("EN", "UK")
    assert (body["tag_handling"], body["ignore_tags"]) == ("xml", ["keep"])

    keys["deepl_api_key"] = "paid"
    DeepLTranslator(2500, httpx.MockTransport(handler)).translate("x", "en", "uk")
    assert seen[1].url.host == "api.deepl.com"


def test_openai_request(keys: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:1234/v1")
    monkeypatch.setenv("SUBGLASS_OPENAI_MODEL", "local")

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://localhost:1234/v1/chat/completions"
        body = json.loads(request.content)
        assert body["model"] == "local"
        assert body["messages"][1] == {"role": "user", "content": "hi"}
        return httpx.Response(200, json={"choices": [{"message": {"content": "привіт"}}]})

    provider = OpenAICompatibleTranslator(2500, httpx.MockTransport(handler))
    assert provider.translate("hi", "en", "uk") == "привіт"


def test_the_key_never_travels_unencrypted(
    keys: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_BASE_URL", "http://api.example.com/v1")
    with pytest.raises(ValueError, match="https"):
        OpenAICompatibleTranslator(2500)


def test_http_errors_are_raised(keys: dict[str, str]) -> None:
    transport = httpx.MockTransport(lambda _r: httpx.Response(429))
    with pytest.raises(httpx.HTTPStatusError):
        DeepLTranslator(2500, transport).translate("x", "en", "uk")


def test_missing_key_explains_what_to_do(keys: dict[str, str]) -> None:
    keys.clear()
    with pytest.raises(MissingApiKeyError, match="keyring set SubGlass deepl_api_key"):
        DeepLTranslator(2500)


def test_identity_provider() -> None:
    provider = IdentityTranslationProvider()
    assert isinstance(provider, TranslationProvider)
    assert provider.translate("same", "en", "en") == "same"
    assert mt_model_id("en", "en") is None


def test_models_open_from_a_folder_with_cyrillic_letters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = io.BytesIO()
    sentencepiece.SentencePieceTrainer.train(
        sentence_iterator=iter(["the cache is full", "a pod restarts"]),
        model_writer=model,
        vocab_size=40,
        hard_vocab_limit=False,
        minloglevel=2,
    )
    folder = tmp_path / "Користувач"
    folder.mkdir()
    for name in ("source.spm", "target.spm"):
        (folder / name).write_bytes(model.getvalue())
    monkeypatch.setattr("ctranslate2.Translator", lambda path, **_: path)
    assert CTranslate2Translator(folder)._source.encode("the cache", out_type=str)


@pytest.mark.slow_model
@pytest.mark.parametrize("target_lang", ["uk", "pl", "ru"])
def test_real_model_keeps_the_term(target_lang: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SUBGLASS_CONFIG_DIR")
    model_id = mt_model_id("en", target_lang)
    assert model_id is not None
    try:
        path = ModelsStore(offline=True).ensure(model_id)
    except ModelMissingError:
        pytest.skip(f"{model_id} is not downloaded")
    repository = LocalJsonGlossaryRepository([asset_path("assets/glossaries/en_it_core.json")])
    dropped: list[PipelineHealthEvent] = []
    service = GlossaryTranslationService(
        repository, CTranslate2Translator(path), target_lang, health_callback=dropped.append
    )
    text = service.translate(
        transcript("Two threads entered a deadlock waiting on mutexes. The event loop is blocked.")
    ).translated_text
    assert all(term in text for term in ("deadlock", "mutex", "event loop"))
    assert text.count(".") == 2
    assert dropped == []


@pytest.mark.slow_model
def test_unfinished_sentences_stay_ukrainian(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SUBGLASS_CONFIG_DIR")
    try:
        translator = CTranslate2Translator(ModelsStore(offline=True).ensure(OPUS_EN_UK))
    except ModelMissingError:
        pytest.skip("opus-mt is not downloaded")
    heard = [
        "That happens because we...",
        "Okay.",
        "A lot.",
        "So...",
        "Just timing the access times.",
    ]
    for text in [*heard, "Still sends traffic there.", "Which is basically doing priming again."]:
        translated = translator.translate(text, "en", "uk")
        russian = r"[ыэёъ]|\b(?:что|как|потому|хорошо|много)\b"
        assert not re.search(russian, translated, re.IGNORECASE), translated


@pytest.mark.slow_model
def test_a_few_words_are_not_repeated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SUBGLASS_CONFIG_DIR")
    try:
        translator = CTranslate2Translator(ModelsStore(offline=True).ensure(QUICKMT_EN_RU))
    except ModelMissingError:
        pytest.skip("quickmt is not downloaded")
    long = "This tool is written in a safe language and it was maintained for many years."
    for text in ("the GLOSS00.", "GLOSS00 and GLOSS01.", f"{long} And the GLOSS00."):
        translated = translator.translate(text, "en", "ru")
        assert re.findall(r"GLOSS\d+", translated) == re.findall(r"GLOSS\d+", text), translated
