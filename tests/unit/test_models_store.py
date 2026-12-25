import hashlib
import os
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from subglass.config.models_store import (
    NLLB,
    OPUS_EN_UK,
    PARAKEET,
    PARAKEET_EN,
    QUICKMT_EN_RU,
    SILERO,
    ModelMissingError,
    ModelsStore,
    Profile,
    asr_model_ids,
    choose_model,
    chosen_model,
    offers_parakeet,
    required_models,
)
from subglass.config.schema import SubGlassConfig

CONTENT = b"weights" * 1000
MANIFEST = {
    "models": {
        "m": {
            "files": {
                "model.bin": {
                    "url": "https://example.test/model.bin",
                    "size": len(CONTENT),
                    "sha256": hashlib.sha256(CONTENT).hexdigest(),
                }
            }
        }
    }
}


class Server:
    def __init__(self, body: bytes = CONTENT, status: int = 200) -> None:
        self.body, self.status, self.hits = body, status, 0

    def store(self, offline: bool = False) -> ModelsStore:
        return ModelsStore(offline, MANIFEST, httpx.MockTransport(self._handle))

    def _handle(self, _request: httpx.Request) -> httpx.Response:
        self.hits += 1
        return httpx.Response(self.status, content=self.body)


def test_download_once_then_work_offline(data_dir: Path) -> None:
    server = Server()
    progress: list[tuple[str, int, int]] = []
    path = server.store().ensure("m", lambda *step: progress.append(step))
    assert path == data_dir / "models" / "m"
    assert (path / "model.bin").read_bytes() == CONTENT
    assert progress[-1] == ("m/model.bin", len(CONTENT), len(CONTENT))
    assert server.store(offline=True).ensure("m") == path
    assert server.hits == 1


@pytest.mark.parametrize("server", [Server(b"tampered"), Server(status=404)])
def test_bad_download_is_not_kept(server: Server, data_dir: Path) -> None:
    with pytest.raises(ModelMissingError, match="subglass models prefetch"):
        server.store().ensure("m")
    assert not (data_dir / "models" / "m" / "model.bin").exists()


def test_lost_connection_goes_on_where_it_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("subglass.config.download.time.sleep", lambda _seconds: None)
    asked: list[str | None] = []

    class Dropped(httpx.SyncByteStream):
        def __iter__(self) -> Iterator[bytes]:
            yield CONTENT[:3000]
            raise httpx.ReadError("connection lost")

    def handle(request: httpx.Request) -> httpx.Response:
        asked.append(request.headers.get("Range"))
        if len(asked) == 1:
            return httpx.Response(200, stream=Dropped())
        span = f"bytes 3000-{len(CONTENT) - 1}/{len(CONTENT)}"
        return httpx.Response(206, content=CONTENT[3000:], headers={"Content-Range": span})

    monkeypatch.setattr("subglass.config.download._CHUNK", 1000)
    path = ModelsStore(False, MANIFEST, httpx.MockTransport(handle)).ensure("m")
    assert (path / "model.bin").read_bytes() == CONTENT
    assert asked == [None, "bytes=3000-"]


@pytest.mark.parametrize("failures", [2, 3])
def test_server_gets_three_chances(monkeypatch: pytest.MonkeyPatch, failures: int) -> None:
    monkeypatch.setattr("subglass.config.download.time.sleep", lambda _seconds: None)
    hits: list[int] = []

    def handle(_request: httpx.Request) -> httpx.Response:
        hits.append(1)
        if len(hits) <= failures:
            raise httpx.ConnectError("no network")
        return httpx.Response(200, content=CONTENT)

    store = ModelsStore(False, MANIFEST, httpx.MockTransport(handle))
    if failures < 3:
        assert (store.ensure("m") / "model.bin").read_bytes() == CONTENT
    else:
        with pytest.raises(ModelMissingError) as error:
            store.ensure("m")
        assert isinstance(error.value.__cause__, httpx.ConnectError)
    assert len(hits) == 3


def test_offline_without_files() -> None:
    server = Server()
    with pytest.raises(ModelMissingError) as error:
        server.store(offline=True).ensure("m")
    assert str(Path("models") / "m") in str(error.value)
    assert server.hits == 0


def test_damaged_file_is_noticed_and_replaced() -> None:
    server = Server()
    path = server.store().ensure("m") / "model.bin"
    path.write_bytes(b"x" * len(CONTENT))
    os.utime(path, (0, 0))  # both writes may fall into one tick of the file system clock
    with pytest.raises(ModelMissingError):
        server.store(offline=True).ensure("m")
    server.store().ensure("m")
    assert path.read_bytes() == CONTENT


def test_unknown_model() -> None:
    with pytest.raises(ValueError, match="Unknown model"):
        ModelsStore().ensure("nope")


def test_required_models_exist_in_the_shipped_manifest() -> None:
    config = SubGlassConfig()
    known = ModelsStore()._models
    for profile in ("cpu", "gpu"):
        assert set(required_models(config, profile)) <= set(known)
    assert "faster-whisper-large-v3-turbo" in required_models(config, "gpu")
    assert "faster-whisper-small.en" in required_models(config, "gpu")  # after a GPU failure
    assert OPUS_EN_UK in required_models(config, "cpu")
    config.translation.target_lang = "ru"
    assert QUICKMT_EN_RU in required_models(config, "cpu")
    config.translation.source_lang = "de"
    assert NLLB in required_models(config, "cpu")
    config.translation.source_lang = "en"
    config.translation.target_lang = "pl"
    assert NLLB in required_models(config, "cpu")
    config.translation.target_lang = "en"
    assert required_models(config, "cpu") == [SILERO, "faster-whisper-small.en"]
    for model in known.values():
        for spec in model["files"].values():
            assert len(spec["sha256"]) == 64 and spec["url"].startswith("https://")


def test_models_for_russian_and_ukrainian_speech() -> None:
    config = SubGlassConfig()
    config.translation.source_lang = "ru"
    assert required_models(config, "cpu") == [SILERO, "faster-whisper-small"]  # only the cards
    config.translation.translate_uk_ru = True
    assert required_models(config, "cpu") == [SILERO, "faster-whisper-small", NLLB]
    config.translation.source_lang = "auto"  # Ukrainian subtitles
    assert required_models(config, "cpu") == [SILERO, "faster-whisper-small", OPUS_EN_UK, NLLB]


@pytest.mark.windows_only
@pytest.mark.parametrize("profile", ["cpu", "gpu"])
@pytest.mark.parametrize("spoken", ["en", "auto"])
def test_models_on_offer(profile: Profile, spoken: str) -> None:
    from subglass.ui.panel import MODELS

    config = SubGlassConfig()
    config.translation.source_lang = spoken
    known = ModelsStore()._models
    for name, (_, megabytes) in MODELS.items():
        if name == PARAKEET:
            continue
        choose_model(config, name, profile)
        assert chosen_model(config, profile) == name
        gpu, cpu = asr_model_ids(config, profile)
        size = sum(spec["size"] for spec in known[gpu or cpu]["files"].values())
        assert abs(size / 1e6 - megabytes) < 10


@pytest.mark.windows_only
def test_the_fast_model_only_hears_english_and_ukrainian() -> None:
    from subglass.ui.panel import MODELS

    config = SubGlassConfig()
    choose_model(config, PARAKEET, "cpu")
    for spoken, model in (("en", PARAKEET_EN), ("uk", PARAKEET)):
        config.translation.source_lang = spoken
        assert asr_model_ids(config, "cpu") == (None, model)
        size = sum(spec["size"] for spec in ModelsStore()._models[model]["files"].values())
        assert abs(size / 1e6 - MODELS[PARAKEET][1]) < 10
    heard = {}
    for spoken in ("en", "uk", "ru", "auto", "pl"):
        config.translation.source_lang = spoken
        heard[spoken] = chosen_model(config, "cpu")
        assert offers_parakeet(config, "cpu") == (heard[spoken] == PARAKEET)
    assert heard == {"en": PARAKEET, "uk": PARAKEET, "ru": "small", "auto": "small", "pl": "small"}
    config.translation.source_lang = "en"  # a GPU failure needs a model that Whisper can load
    assert asr_model_ids(config, "gpu") == (
        "faster-whisper-large-v3-turbo",
        "faster-whisper-small.en",
    )
