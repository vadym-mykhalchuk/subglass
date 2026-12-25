"""The composition root with a real window, tray and threads, and fake models."""

import json
import sys
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

if sys.platform != "win32":
    pytest.skip("needs Win32", allow_module_level=True)

import subglass.app as app_module
from benchmarks.fakes import EnergyVad, ManualCapture, PhraseBook, ScriptedAsr, noise, tone
from subglass.app import SubGlassApp
from subglass.asr.topics import TOPIC_HINTS
from subglass.audio.resampler import StreamingResampler
from subglass.config.loader import data_dir, load_config
from subglass.config.models_store import PARAKEET, ModelMissingError, choose_model
from subglass.config.schema import SubGlassConfig, VadConfig
from subglass.contracts.models import FRAME_MS, AudioFrame, now_ms
from subglass.glossary.loader import LocalJsonGlossaryRepository
from subglass.mt.base import IdentityTranslationProvider
from subglass.mt.circuit_breaker import CircuitBreakerTranslationProvider
from subglass.mt.service import GlossaryTranslationService
from subglass.observability.logging import setup_logging
from subglass.pipeline import factory as factory_module
from subglass.pipeline.factory import PipelineFactory, glossary_paths, resolve_profile
from subglass.pipeline.orchestrator import Pipeline
from subglass.vad.chunker import VadChunker

pytestmark = [pytest.mark.windows_only, pytest.mark.integration]


class FakeFactory:
    error: Exception | None = None

    def __init__(self, config: SubGlassConfig, health, _notice) -> None:
        self.config, self.health = config, health

    def download(self) -> None:
        if self.config.asr.cpu_model_en == "base.en":
            raise ModelMissingError("base.en", data_dir())

    def forget_unused(self) -> None:
        self.forgot = self.config.translation.target_lang

    def others(self, language: str) -> dict[str, IdentityTranslationProvider]:
        return {}

    def provider(self, language: str):
        if language == "pl":
            raise ModelMissingError("nllb", data_dir())
        return IdentityTranslationProvider() if language == "en" else PhraseBook()

    def pipeline(self) -> Pipeline:
        if self.error:
            raise self.error
        repository = LocalJsonGlossaryRepository(glossary_paths(self.config))
        return Pipeline(
            ManualCapture,
            VadChunker(VadConfig(partial_cadence_ms=0), EnergyVad()),
            ScriptedAsr(),
            GlossaryTranslationService(repository, PhraseBook(), "uk"),
            health_callback=self.health,
        )


# Qt objects must die on the UI thread, but a garbage collection may start on any thread.
ALIVE: list[SubGlassApp] = []


@pytest.fixture
def make_app(qtbot, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(app_module, "PipelineFactory", FakeFactory)
    started: list[SubGlassApp] = []

    def make(config: SubGlassConfig | None = None) -> SubGlassApp:
        config = config or SubGlassConfig()
        config.ui.hotkey_toggle_interactive = "Ctrl+Alt+Shift+7"
        config.ui.hotkey_pause = "Ctrl+Alt+Shift+8"
        config.ui.hotkey_hide = "Ctrl+Alt+Shift+9"
        setup_logging(config)
        app = SubGlassApp(config, [])
        qtbot.addWidget(app.window)
        started.append(app)
        ALIVE.append(app)
        app.start()
        return app

    yield make
    for app in started:
        app.shutdown()


def test_sound_becomes_a_subtitle(make_app, qtbot) -> None:
    app = make_app()
    assert app.window.isVisible()
    qtbot.waitUntil(lambda: app._status == "listening", timeout=3000)
    frames = StreamingResampler(48_000, 2).process(np.concatenate([tone(1.5), noise(1.0)]))
    for i, pcm in enumerate(frames):
        while app._pipeline.audio_queue.qsize() > 50:
            time.sleep(0.001)
        app._pipeline._capture.emit(AudioFrame(i, now_ms() + i * FRAME_MS, pcm, "test"))
    qtbot.waitUntil(lambda: bool(app.window._payload.utterances), timeout=3000)
    (line,) = app.window._payload.utterances
    assert line.translated_text.startswith("closure захоплює")
    assert app.window.notice == ""


def test_controls(make_app, qtbot) -> None:
    app = make_app()
    qtbot.waitUntil(lambda: app._status == "listening", timeout=3000)
    app.toggle_pause()
    qtbot.waitUntil(lambda: app._status == "paused", timeout=1000)
    assert app.tray.paused.isChecked()
    assert app.tray.icon.toolTip() == "SubGlass · Пауза"
    for language, tip in (("ru", "Пауза"), ("en", "Paused")):
        app.panel.locale_box.setCurrentIndex(app.panel.locale_box.findData(language))
        assert app.tray.icon.toolTip() == f"SubGlass · {tip}"
        assert app.window.ui_language == language
    for language in ("uk", "ru"):  # cards follow the subtitles, not the interface
        app.panel.target.setCurrentIndex(app.panel.target.findData(language))
        qtbot.waitUntil(lambda own=language: app.window.card_language == own, timeout=1000)
    qtbot.waitUntil(lambda: not app._pending, timeout=1000)
    app.toggle_pause()
    qtbot.waitUntil(lambda: app._status == "listening", timeout=1000)
    app.toggle_interactive()
    assert app.window.interaction_mode == "interactive" and app.tray.interactive.isChecked()
    app.toggle_hidden()
    assert not app.window.isVisible() and app.tray.hidden.isChecked()
    app.tray.bilingual.trigger()
    assert app._pipeline.translator.lock_mode == "bilingual_gloss"
    assert load_config().glossary.lock_mode == "bilingual_gloss"


def test_window_options_are_saved_and_restored(make_app, monkeypatch: pytest.MonkeyPatch) -> None:
    app = make_app()
    home = app.window.placement()
    app.tray.hide_from_share.trigger()
    app.shutdown()
    saved = load_config()
    assert saved.ui.hide_from_screen_share and saved.overlay == home

    again = make_app(saved)
    assert again.window.placement() == home
    monkeypatch.setattr(app_module, "hide_from_capture", lambda *_: False)
    again.tray.hide_from_share.trigger()
    assert again.tray.hide_from_share.isChecked()  # still hidden, so the box stays ticked
    assert load_config().ui.hide_from_screen_share


def test_language_switch(make_app, qtbot) -> None:
    app = make_app()
    qtbot.waitUntil(lambda: app._status == "listening", timeout=3000)
    app.tray.languages["en"].trigger()
    qtbot.waitUntil(lambda: app._pipeline.translator.target_lang == "en", timeout=2000)
    qtbot.waitUntil(lambda: load_config().translation.target_lang == "en", timeout=2000)
    assert app._factory.forgot == "en"  # the Ukrainian model does not stay in memory

    app.tray.languages["pl"].trigger()  # its model cannot be loaded
    qtbot.waitUntil(app.tray.languages["en"].isChecked, timeout=2000)
    assert app._pipeline.translator.target_lang == "en"
    assert load_config().translation.target_lang == "en"


def test_speech_settings_change_while_running(make_app, qtbot) -> None:
    config = SubGlassConfig()
    config.asr.profile = "cpu"
    app = make_app(config)
    panel = app.panel
    qtbot.waitUntil(lambda: panel.phase == "ready", timeout=3000)
    first = app._pipeline
    assert not panel.only_cards.isEnabled()  # English is always translated

    app.toggle_pause()
    panel.spoken.setCurrentIndex(panel.spoken.findData("auto"))
    assert not panel.spoken.isEnabled() and not panel.model.isEnabled()
    qtbot.waitUntil(lambda: app._pipeline not in (None, first), timeout=5000)
    qtbot.waitUntil(lambda: panel.phase == "paused", timeout=2000)  # still paused
    assert not first._workers[0].is_alive() and not hasattr(first, "_asr")  # its model is freed
    assert load_config().translation.source_lang == "auto"
    assert panel.only_cards.isChecked() and panel.only_cards.isEnabled()

    second = app._pipeline
    panel.only_cards.click()
    qtbot.waitUntil(lambda: app._pipeline not in (None, second), timeout=5000)
    qtbot.waitUntil(lambda: load_config().translation.translate_uk_ru, timeout=2000)


def test_fast_model_is_offered_where_it_works(make_app, qtbot) -> None:
    config = SubGlassConfig()
    config.asr.profile = "cpu"
    app = make_app(config)
    panel = app.panel
    qtbot.waitUntil(lambda: panel.phase == "ready", timeout=3000)
    first = app._pipeline
    panel.model.setCurrentIndex(panel.model.findData(PARAKEET))
    qtbot.waitUntil(lambda: panel.phase == "ready" and app._pipeline not in (None, first))
    assert panel.model.currentData() == PARAKEET and panel.topic.isEnabled()
    qtbot.waitUntil(lambda: load_config().asr.cpu_model_en == PARAKEET, timeout=2000)
    second = app._pipeline
    panel.spoken.setCurrentIndex(panel.spoken.findData("ru"))
    qtbot.waitUntil(lambda: panel.phase == "ready" and app._pipeline not in (None, second))
    assert panel.model.findData(PARAKEET) == -1 and panel.model.currentData() == "small"


def test_failed_model_download_keeps_the_old_one(make_app, qtbot) -> None:
    config = SubGlassConfig()
    config.asr.profile = "cpu"
    app = make_app(config)
    box = app.panel.model
    qtbot.waitUntil(lambda: app.panel.phase == "ready", timeout=3000)
    pipeline = app._pipeline
    box.setCurrentIndex(box.findData("base"))
    qtbot.waitUntil(lambda: app.panel.phase == "ready" and box.currentData() == "small")
    assert app._pipeline is pipeline and app._status == "listening"
    assert load_config().asr.cpu_model_en == config.asr.cpu_model_en == "small.en"


def test_language_picked_while_loading(make_app, qtbot) -> None:
    config = SubGlassConfig()
    config.translation.target_lang = "en"  # the fake pipeline always starts with "uk"
    app = make_app(config)
    qtbot.waitUntil(lambda: app._status == "listening", timeout=3000)
    qtbot.waitUntil(lambda: app._pipeline.translator.target_lang == "en", timeout=2000)


def test_only_placement_is_saved_on_exit(make_app) -> None:
    config = SubGlassConfig()
    config.asr.profile = "cpu"  # as if it came from the command line
    app = make_app(config)
    app.window.resize(700, 200)
    app.shutdown()
    saved = load_config()
    assert (saved.overlay.width, saved.overlay.height) == (700, 200)
    assert saved.asr.profile == "auto"


@pytest.mark.parametrize(
    ("error", "notice", "code"),
    [
        (ModelMissingError("m", data_dir()), "Перевірте з’єднання", "MODEL_MISSING_OFFLINE"),
        (MemoryError("bad allocation"), "Закрийте зайві програми", None),
    ],
)
def test_failed_start_is_explained(
    make_app, qtbot, monkeypatch: pytest.MonkeyPatch, error: Exception, notice: str, code: str
) -> None:
    monkeypatch.setattr(FakeFactory, "error", error)
    app = make_app()
    qtbot.waitUntil(lambda: app._status == "error", timeout=3000)
    qtbot.waitUntil(lambda: notice in app.window.notice, timeout=1000)
    log = (data_dir() / "logs" / "subglass.jsonl").read_text(encoding="utf-8").splitlines()
    codes = {json.loads(line).get("event_code") for line in log}
    assert code in codes


def test_factory_chooses_providers(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setattr(factory_module, "CTranslate2Translator", lambda path, threads: PhraseBook())
    monkeypatch.setattr(PipelineFactory, "_ensure", lambda self, model_id: tmp_path / model_id)
    monkeypatch.setattr("subglass.mt.cloud_api.get_secret", lambda name: "key")
    config = SubGlassConfig()
    config.asr.profile = "cpu"
    factory = PipelineFactory(config, lambda e: None, lambda text: None)
    assert isinstance(factory.provider("en"), IdentityTranslationProvider)
    assert factory.provider("uk") is factory.provider("uk")  # one copy of the model in memory
    config.translation.mt_provider = "cloud_deepl"
    assert isinstance(factory.provider("uk"), CircuitBreakerTranslationProvider)


@pytest.mark.parametrize(
    ("spoken", "asked", "used"), [("en", 500, 256), ("uk", 0, 0), ("ru", 500, 500)]
)
def test_fast_model_gets_more_drafts(monkeypatch, tmp_path, spoken, asked, used) -> None:
    monkeypatch.setattr(PipelineFactory, "_ensure", lambda self, model_id: tmp_path / model_id)
    monkeypatch.setattr("subglass.vad.silero.OnnxSileroVad", lambda path: EnergyVad())
    built = {}
    for name in ("ParakeetProvider", "FasterWhisperProvider"):
        monkeypatch.setattr(
            factory_module, name, lambda *_, kind=name, **options: built.update(options) or kind
        )
    monkeypatch.setattr(
        factory_module,
        "Pipeline",
        lambda *parts: built.update(vad=parts[1], asr=parts[2], mt=parts[3]),
    )
    config = SubGlassConfig()
    config.asr.profile = "cpu"
    config.translation.mt_provider = "identity"
    config.translation.source_lang = spoken
    config.vad.partial_cadence_ms = asked
    choose_model(config, PARAKEET, "cpu")
    PipelineFactory(config, lambda e: None, lambda text: None).pipeline()
    assert built["asr"] == ("FasterWhisperProvider" if spoken == "ru" else "ParakeetProvider")
    assert spoken == "ru" or "Kubernetes" in built["topics"][TOPIC_HINTS["devops"]]
    assert built["vad"]._configured_cadence == round(used / FRAME_MS)
    assert config.vad.partial_cadence_ms == asked  # the settings stay as they were
    assert set(built["mt"]._matcher._native) == {spoken} - {"en"}  # the first phrase does not wait


def test_both_big_models_load_at_once(monkeypatch, tmp_path) -> None:
    speech_started, translator_started = threading.Event(), threading.Event()
    done: list[str] = []

    def recogniser(*_: object, **_options: object) -> ScriptedAsr:
        speech_started.set()
        assert translator_started.wait(5)
        time.sleep(0.05)
        done.append("speech")
        return ScriptedAsr()

    def translator(*_: object) -> PhraseBook:
        translator_started.set()
        assert speech_started.wait(5)
        raise MemoryError

    monkeypatch.setattr(PipelineFactory, "_ensure", lambda self, model_id: tmp_path / model_id)
    monkeypatch.setattr("subglass.vad.silero.OnnxSileroVad", lambda path: EnergyVad())
    monkeypatch.setattr(factory_module, "FasterWhisperProvider", recogniser)
    monkeypatch.setattr(factory_module, "CTranslate2Translator", translator)
    config = SubGlassConfig()
    config.asr.profile = "cpu"
    with pytest.raises(MemoryError):
        PipelineFactory(config, lambda e: None, lambda text: None).pipeline()
    assert done == ["speech"]  # "Try again" does not start next to a model that still loads


def test_factory_translates_russian_only_when_asked(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(factory_module, "CTranslate2Translator", lambda path, threads: PhraseBook())
    monkeypatch.setattr(PipelineFactory, "_ensure", lambda self, model_id: tmp_path / model_id)
    config = SubGlassConfig()
    config.asr.profile = "cpu"
    factory = PipelineFactory(config, lambda e: None, lambda text: None)
    assert factory.others("uk") == {}
    config.translation.source_lang = "auto"
    assert isinstance(factory.provider("uk"), PhraseBook)
    kinds = {k: type(v) for k, v in factory.others("uk").items()}
    assert kinds == {"ru": IdentityTranslationProvider, "uk": IdentityTranslationProvider}
    config.translation.translate_uk_ru = True
    kinds = {k: type(v) for k, v in factory.others("uk").items()}
    assert kinds == {"ru": PhraseBook, "uk": IdentityTranslationProvider}
    config.translation.translate_uk_ru = False
    factory.download()
    assert len(factory._local) == 1  # the Russian model does not stay in memory


def test_unhandled_error_is_logged() -> None:
    setup_logging(SubGlassConfig())
    app_module.log_unhandled(ValueError, ValueError("boom"), None)
    log = (data_dir() / "logs" / "subglass.jsonl").read_text(encoding="utf-8")
    assert "ValueError: boom" in log


def test_small_rules() -> None:
    assert (resolve_profile("gpu"), resolve_profile("cpu")) == ("gpu", "cpu")
    config = SubGlassConfig()
    config.glossary.packs = ["assets/glossaries/en_it_core.json", "mine.json"]
    bundled, own = glossary_paths(config)
    assert bundled.exists() and own == data_dir() / "mine.json"


def test_packed_program_without_cuda_libraries_uses_the_cpu(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr("ctranslate2.get_cuda_device_count", lambda: 1)
    assert resolve_profile("auto") == "gpu"
    monkeypatch.setattr(app_module.sys, "flags", SimpleNamespace(no_site=1))
    monkeypatch.setattr(app_module.sys, "prefix", str(tmp_path))
    assert resolve_profile("auto") == "cpu"
    (tmp_path / "cublas64_12.dll").touch()
    assert resolve_profile("auto") == "gpu"


def test_first_run_panel(qtbot, monkeypatch):
    monkeypatch.setattr(app_module, "PipelineFactory", FakeFactory)
    config = SubGlassConfig()
    app = SubGlassApp(config, [])
    ALIVE.append(app)
    qtbot.addWidget(app.window)
    try:
        app.open()
        panel = app.panel
        assert panel.phase == "setup" and app._pipeline is None
        assert "МБ" in panel.info.text()
        for language, title in (("ru", "Субтитры для звука"), ("en", "Captions for your")):
            panel.locale_box.setCurrentIndex(panel.locale_box.findData(language))
            app._render_panel()
            assert title in panel.title.text()
            assert load_config().runtime.ui_language == language
        panel.font_slider.setValue(19)
        panel.opacity.setValue(55)
        panel.topic.setCurrentIndex(panel.topic.findData("devops"))
        panel.gloss.click()
        panel.move_button.click()
        assert app.window.isVisible() and app.window.interaction_mode == "interactive"
        panel.move_button.click()
        panel.primary.click()
        qtbot.waitUntil(lambda: panel.phase == "ready", timeout=4000)
        assert load_config().runtime.setup_complete
        assert app._pipeline.translator.lock_mode == "bilingual_gloss"
        assert panel.primary.property("running")
        panel.primary.click()
        qtbot.waitUntil(lambda: panel.phase == "paused")
        assert not panel.primary.property("running")
        panel.primary.click()
        qtbot.waitUntil(lambda: panel.phase == "ready")
        panel.hide_subs.click()
        assert not app.window.isVisible()
        panel.hide_subs.click()
        assert app.window.isVisible()
        panel.target.setCurrentIndex(panel.target.findData("en"))
        qtbot.waitUntil(lambda: load_config().translation.target_lang == "en")
        panel.tray_available = lambda: True
        panel.close()
        assert not panel.isVisible()
        app.tray.open_panel.trigger()
        assert panel.isVisible()
    finally:
        app.shutdown()
    saved = load_config()
    assert saved.asr.topic == "devops"
    assert (saved.ui.font_size_pt, saved.ui.opacity) == (19, 0.55)


def test_retry_after_failed_start(make_app, qtbot, monkeypatch):
    monkeypatch.setattr(FakeFactory, "error", ModelMissingError("m", data_dir()))
    app = make_app()
    qtbot.waitUntil(lambda: app.panel.phase == "retry")
    monkeypatch.setattr(FakeFactory, "error", None)
    app.panel.primary.click()
    qtbot.waitUntil(lambda: app.panel.phase == "ready")
    assert app._pipeline is not None


def test_offline_never_uses_cloud(monkeypatch, tmp_path):
    monkeypatch.setattr(factory_module, "CTranslate2Translator", lambda path, threads: PhraseBook())
    monkeypatch.setattr(PipelineFactory, "_ensure", lambda self, model_id: tmp_path / model_id)
    config = SubGlassConfig()
    config.asr.profile = "cpu"
    config.runtime.offline_mode = True
    config.translation.mt_provider = "cloud_openai"
    factory = PipelineFactory(config, lambda e: None, lambda text: None)
    assert isinstance(factory.provider("uk"), PhraseBook)


def test_hide_shortcut_conflict_uses_visible_fallback(qapp, qtbot, monkeypatch, make_app):
    from subglass.ui import win32_interop

    original = win32_interop.user32.RegisterHotKey
    current = []

    def register(hwnd, index, flags, key):
        if key == ord("H") and flags & 0xF == 9:
            return False
        return original(hwnd, index, flags, key)

    monkeypatch.setattr(win32_interop.user32, "RegisterHotKey", register)
    monkeypatch.setattr(
        app_module.SystemTrayController, "notify", lambda _, text: current.append(text)
    )
    config = SubGlassConfig()
    app = SubGlassApp(config, [])
    ALIVE.append(app)
    qtbot.addWidget(app.window)
    try:
        app.open()
        app._tick()
        key = config.ui.hotkey_hide
        assert key in ("Ctrl+Alt+Shift+H", "Win+Alt+Shift+H")
        assert key in app.panel.shortcuts.text() and key in app.tray.hidden.text()
        assert key == app.panel.hide_subs.toolTip()
        assert load_config().ui.hotkey_hide == "Win+Alt+H"
        assert current == []
        app._hotkeys._actions[3]()
        assert app.panel.hide_subs.isChecked() and app.tray.hidden.isChecked()
    finally:
        app.shutdown()


def test_no_shortcut_still_has_working_controls(make_app, qtbot, monkeypatch):
    from subglass.ui import win32_interop

    notices = []
    monkeypatch.setattr(win32_interop.user32, "RegisterHotKey", lambda *_: False)
    monkeypatch.setattr(
        app_module.SystemTrayController, "notify", lambda _, msg: notices.append(msg)
    )
    app = make_app()
    qtbot.waitUntil(lambda: app.panel.phase == "ready")
    assert "—" in app.panel.shortcuts.text()
    assert not notices
    app.panel.hide_subs.click()
    assert not app.window.isVisible()
    app.tray.hidden.trigger()
    assert app.window.isVisible()
