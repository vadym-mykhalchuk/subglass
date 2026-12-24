"""Composition root: builds the pipeline in the background and drives the UI."""

from __future__ import annotations

import os
import queue
import re
import signal
import sys
import threading
from collections.abc import Callable
from concurrent.futures import Future, wait
from pathlib import Path
from types import TracebackType

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QCursor
from PyQt6.QtWidgets import QApplication, QSystemTrayIcon

from subglass.asr.base import ASRProvider
from subglass.asr.faster_whisper import FasterWhisperProvider
from subglass.asr.parakeet import ParakeetProvider
from subglass.asr.stabilizer import AsrStabilizer
from subglass.asr.topics import DOMAIN_HINT as DOMAIN_HINT
from subglass.asr.topics import topic_hint
from subglass.audio.capture import CaptureThread
from subglass.config.loader import asset_path, data_dir, load_config, save_config
from subglass.config.models_store import (
    PARAKEET,
    SILERO,
    ModelMissingError,
    ModelsStore,
    Profile,
    asr_model_ids,
    choose_model,
    required_models,
    translation_model,
    translation_models,
)
from subglass.config.schema import SPOKEN, SubGlassConfig, VadConfig
from subglass.contracts.models import (
    HealthCallback,
    LockMode,
    OverlayRenderPayload,
    PipelineHealthEvent,
    StatusBadge,
    now_ms,
)
from subglass.glossary.loader import LocalJsonGlossaryRepository
from subglass.mt.base import IdentityTranslationProvider, TranslationProvider
from subglass.mt.circuit_breaker import CircuitBreakerTranslationProvider
from subglass.mt.ctranslate2_local import CTranslate2Translator
from subglass.mt.service import GlossaryTranslationService
from subglass.observability.logging import LOGGER, log_health, setup_logging
from subglass.observability.metrics import MetricsRegistry
from subglass.pipeline.orchestrator import Pipeline
from subglass.ui.overlay_state import SubtitleState, card_language
from subglass.ui.overlay_window import Card, OverlayWindow
from subglass.ui.panel import Panel, Phase, brand_icon
from subglass.ui.tray import SystemTrayController
from subglass.ui.win32_interop import (
    GlobalHotkeyManager,
    enable_per_monitor_dpi_v2,
    hide_from_capture,
    is_first_instance,
    panel_requested,
    request_panel,
    set_application_identity,
    set_taskbar_identity,
)

UI_TICK_MS = 33
FAST_CADENCE_MS = 256
# Events worth a Windows notification. The event itself carries the English text.
_NOTIFY = {
    "CONFIG_QUARANTINED": (
        "Файл налаштувань пошкоджено. Діють стандартні, старий файл збережено.",
        "Файл настроек повреждён. Действуют стандартные, старый файл сохранён.",
    ),
    "VRAM_PRESSURE_DEGRADE": (
        "Відеокарта недоступна, тому розпізнаємо на процесорі.",
        "Видеокарта недоступна, поэтому распознаём на процессоре.",
    ),
    "LANGUAGE_FAILED": (
        "Не вдалося завантажити цю мову. Залишили попередню.",
        "Не удалось загрузить этот язык. Оставили прежний.",
    ),
    "SPEECH_FAILED": (
        "Не вдалося завантажити модель. Залишили попередню.",
        "Не удалось загрузить модель. Оставили прежнюю.",
    ),
    "SCREEN_SHARE_VISIBLE": (
        "Windows не змінила цього. На показі екрана субтитри видно всім.",
        "Windows этого не изменила. При показе экрана субтитры видны всем.",
    ),
}


def resolve_profile(requested: str) -> Profile:
    if requested != "auto":
        return "gpu" if requested == "gpu" else "cpu"
    # Only the packed program runs without `site`; the CPU build has no CUDA libraries.
    if sys.flags.no_site and not list(Path(sys.prefix).glob("cublas64*.dll")):
        return "cpu"
    import ctranslate2

    return "gpu" if ctranslate2.get_cuda_device_count() > 0 else "cpu"


def glossary_paths(config: SubGlassConfig) -> list[Path]:
    """Relative packs are looked up among the bundled assets, then in the data folder."""
    paths = []
    for pack in config.glossary.packs:
        if Path(pack).is_absolute():
            paths.append(Path(pack))
            continue
        try:
            paths.append(asset_path(pack))
        except FileNotFoundError:
            paths.append(data_dir() / pack)
    return paths


class PipelineFactory:
    """Loads models. Every method may block for seconds, so call it off the UI thread."""

    def __init__(
        self, config: SubGlassConfig, health: HealthCallback, notice: Callable[[str], None]
    ) -> None:
        self._config = config
        self._health = health
        self._notice = notice
        self._profile = resolve_profile(config.asr.profile)
        self._store = ModelsStore(offline=config.runtime.offline_mode)
        self._local: dict[str, CTranslate2Translator] = {}

    def _ensure(self, model_id: str) -> Path:
        return self._store.ensure(
            model_id,
            lambda name, done, total: self._notice(f"Downloading {name}: {done * 100 // total}%"),
        )

    def download(self) -> None:
        for model_id in required_models(self._config, self._profile):
            self._ensure(model_id)
        self.forget_unused()

    def forget_unused(self) -> None:
        """Each translation model takes 300 to 600 MB of memory."""
        needed = required_models(self._config, self._profile)
        self._local = {name: model for name, model in self._local.items() if name in needed}

    def others(self, target_lang: str) -> dict[str, TranslationProvider]:
        """Providers for the other languages that may be heard besides the main one."""
        if self._config.translation.source_lang != "auto":
            return {}
        return {spoken: self.provider(target_lang, spoken) for spoken in SPOKEN if spoken != "en"}

    def provider(self, target_lang: str, spoken: str = "") -> TranslationProvider:
        translation = self._config.translation
        main = "en" if translation.source_lang == "auto" else translation.source_lang
        model_id = translation_model(self._config, spoken or main, target_lang)
        if model_id is None:
            return IdentityTranslationProvider()
        if model_id not in self._local:
            threads = 4 if self._profile == "gpu" else 2
            self._local[model_id] = CTranslate2Translator(self._ensure(model_id), threads)
        local = self._local[model_id]
        if translation.mt_provider == "ctranslate2" or self._config.runtime.offline_mode:
            return local
        from subglass.mt.cloud_api import DeepLTranslator, OpenAICompatibleTranslator

        cloud = (
            DeepLTranslator
            if translation.mt_provider == "cloud_deepl"
            else OpenAICompatibleTranslator
        )
        return CircuitBreakerTranslationProvider(
            cloud(translation.cloud_timeout_ms), local, self._health
        )

    def pipeline(self) -> Pipeline:
        """Load every model of the session and connect them. Nothing runs until `start()`."""
        from subglass.vad.chunker import VadChunker
        from subglass.vad.silero import OnnxSileroVad

        config = self._config
        # First the downloads, one after another: the panel has room for one percentage.
        engine = OnnxSileroVad(self._ensure(SILERO) / "silero_vad_v5.onnx")
        for model_id in translation_models(config):
            self._ensure(model_id)
        gpu, cpu = asr_model_ids(config, self._profile)
        gpu_path = self._gpu_model(gpu) if gpu else None
        if gpu_path is None:
            self._ensure(cpu)
        # Then the two big models side by side, which takes a third less time.
        speech = _in_background(lambda: self._recogniser(gpu_path, cpu))
        try:
            translator = self._translator()
        finally:
            wait([speech])  # after a failure nothing may load behind the next attempt
        return Pipeline(
            lambda emit, health: CaptureThread(
                emit, config.audio.device_id, config.audio.watchdog_silence_ms, health
            ),
            VadChunker(self._vad_config(cpu), engine),
            speech.result(),
            translator,
            AsrStabilizer(topic_hint(config)),
            MetricsRegistry(config.observability.metrics_window_size),
            self._health,
        )

    def _gpu_model(self, model_id: str) -> Path | None:
        """The folder of the model for the graphics card, or None if it cannot be downloaded."""
        try:
            return self._ensure(model_id)
        except ModelMissingError:
            text = "GPU model unavailable. Using CPU."
            self._health(PipelineHealthEvent("asr", "warning", "VRAM_PRESSURE_DEGRADE", text))
            return None

    def _recogniser(self, gpu_path: Path | None, cpu: str) -> ASRProvider:
        config = self._config
        if cpu == PARAKEET:
            return ParakeetProvider(self._ensure(cpu), config.translation.source_lang)
        return FasterWhisperProvider(
            cpu_model=lambda: self._ensure(cpu),
            gpu_model=gpu_path,
            source_lang=config.translation.source_lang,
            compute_type_gpu=config.asr.compute_type_gpu,
            compute_type_cpu=config.asr.compute_type_cpu,
            health_callback=self._health,
        )

    def _vad_config(self, cpu: str) -> VadConfig:
        vad = self._config.vad
        if cpu != PARAKEET:
            return vad
        # Its captions come sooner only if the drafts do too. Zero still means no drafts.
        cadence = min(vad.partial_cadence_ms, FAST_CADENCE_MS)
        return vad.model_copy(update={"partial_cadence_ms": cadence})

    def _translator(self) -> GlossaryTranslationService:
        config = self._config
        target_lang = config.translation.target_lang
        translator = GlossaryTranslationService(
            LocalJsonGlossaryRepository(glossary_paths(config), config.glossary.hot_reload),
            self.provider(target_lang),
            target_lang,
            config.glossary.lock_mode,
            self._health,
            self.others(target_lang),
        )
        spoken = config.translation.source_lang
        translator.warmup(SPOKEN if spoken == "auto" else (spoken,))
        return translator


def _in_background[T](task: Callable[[], T]) -> Future[T]:
    """Like an executor, but its thread does not keep SubGlass alive after the user quits."""
    future: Future[T] = Future()

    def work() -> None:
        try:
            future.set_result(task())
        except Exception as error:
            future.set_exception(error)

    threading.Thread(target=work, name="SpeechModelLoader", daemon=True).start()
    return future


class SubGlassApp:
    """Owns the UI. Worker threads talk to it only through queues it polls."""

    def __init__(self, config: SubGlassConfig, early_events: list[PipelineHealthEvent]) -> None:
        self._config = config
        self._events: queue.SimpleQueue[PipelineHealthEvent] = queue.SimpleQueue()
        self._pipeline: Pipeline | None = None
        self._factory: PipelineFactory | None = None
        self._failed = False
        self._begun = False
        self._pending = False
        self._greeted: Pipeline | None = None  # the pipeline that already has the UI settings
        self._unsaved: list[Callable[[SubGlassConfig], None]] = []
        self._save_first = False
        self._switch_lock = threading.RLock()
        self._publish_lock = threading.Lock()
        self._last_panel: tuple[object, ...] = ()
        self._error: Exception | None = None
        self._estimate = 0
        self._switch_id = 0
        self._closing = threading.Event()
        self._notice = "Starting…"
        self._latency_ms = 0.0
        self._status: StatusBadge = "reconnecting"
        self._state = SubtitleState(config.ui.max_visible_utterances, config.ui.subtitle_ttl_ms)
        self.window = OverlayWindow(config.ui, config.overlay)
        self.window.ui_language = config.runtime.ui_language
        icon = brand_icon()
        self.panel = Panel(config, icon, resolve_profile(config.asr.profile))
        self.panel.tray_available = QSystemTrayIcon.isSystemTrayAvailable
        self.tray = SystemTrayController(
            icon,
            config,
            languages=("uk", "pl", "ru", "en"),
            on_interactive=self.toggle_interactive,
            on_pause=self.toggle_pause,
            on_hide=self.toggle_hidden,
            on_bilingual=self.set_bilingual,
            on_hide_from_share=self.set_hidden_from_share,
            on_language=self.set_language,
            on_open_folder=lambda: os.startfile(data_dir()),
            on_quit=self.quit,
            on_open=self.panel.reveal,
        )
        self.panel.primary_clicked.connect(self._primary)
        self.panel.exit_requested.connect(self.quit)
        self.panel.language_changed.connect(self.set_language)
        self.panel.topic_changed.connect(self._topic)
        self.panel.spoken_changed.connect(self.set_spoken)
        self.panel.model_changed.connect(self.set_model)
        self.panel.only_cards.clicked.connect(self.set_only_cards)
        self.panel.locale_changed.connect(self._locale)
        self.panel.move_button.clicked.connect(self.toggle_interactive)
        self.panel.hide_subs.clicked.connect(self.toggle_hidden)
        self.panel.gloss.clicked.connect(self.set_bilingual)
        self.panel.folder.clicked.connect(lambda: os.startfile(data_dir()))
        self.panel.style_changed.connect(self._style)
        self._save_style = QTimer(self.panel)
        self._save_style.setSingleShot(True)
        self._save_style.timeout.connect(self._write_style)
        self.panel.reflect(config.ui.interaction_mode == "interactive", False)
        self.window.tray_menu = self.tray.menu
        self.tray.interactive.setChecked(config.ui.interaction_mode == "interactive")
        self._hotkeys = GlobalHotkeyManager(self.report)
        app = QApplication.instance()
        assert app is not None
        app.installNativeEventFilter(self._hotkeys)
        ui = config.ui
        ui.hotkey_toggle_interactive = self._hotkeys.bind(
            ui.hotkey_toggle_interactive, "S", self.toggle_interactive
        )
        ui.hotkey_pause = self._hotkeys.bind(ui.hotkey_pause, "P", self.toggle_pause)
        ui.hotkey_hide = self._hotkeys.bind(ui.hotkey_hide, "H", self.toggle_hidden)
        self.tray.relabel()
        self.panel.relabel()
        self._hidden = False
        for event in early_events:
            self.report(event)
        if config.ui.hide_from_screen_share:
            self._hide_from_share(True)
        self._timer = QTimer()
        self._timer.timeout.connect(self._tick)
        self._timer.start(UI_TICK_MS)

    def open(self) -> None:
        self.panel.reveal()
        if self._config.runtime.setup_complete:
            self.start()
        else:
            self._estimate_size()
            self._render_panel()

    def _estimate_size(self) -> None:
        profile = resolve_profile(self._config.asr.profile)
        try:
            size = ModelsStore().missing_bytes(required_models(self._config, profile))
            self._estimate = (size + 999999) // 1000000
        except KeyError, OSError:
            self._estimate = 0

    def _primary(self) -> None:
        if self._pipeline is None:
            self._save_first = True
            self.start()
        else:
            self.toggle_pause()

    def _locale(self, language: str) -> None:
        self._config.runtime.ui_language = language  # type: ignore[assignment]
        self.window.ui_language = language
        self.tray.relabel()

        def edit(saved: SubGlassConfig) -> None:
            saved.runtime.ui_language = self._config.runtime.ui_language

        _edit_saved_config(edit)
        self._last_panel = ()

    def _topic(self, topic: str) -> None:
        self._config.asr.topic = topic  # type: ignore[assignment]
        if pipeline := self._pipeline:
            pipeline.set_topic(topic_hint(self._config))

        def edit(saved: SubGlassConfig) -> None:
            saved.asr.topic = self._config.asr.topic

        _edit_saved_config(edit)

    def _style(self, size: int, opacity: int) -> None:
        ui = self._config.ui
        ui.font_size_pt = size
        ui.opacity = opacity / 100
        self.window.set_appearance(ui)
        self._save_style.start(300)

    def _write_style(self) -> None:
        def edit(saved: SubGlassConfig) -> None:
            saved.ui.font_size_pt = self._config.ui.font_size_pt
            saved.ui.opacity = self._config.ui.opacity

        _edit_saved_config(edit)

    def start(self) -> None:
        if self._begun and not self._failed:
            return
        self._failed = False
        self._error = None
        self._begun = True
        self._notice = "Loading models…"
        if not self.tray.hidden.isChecked():
            self.window.show()
        self._render_panel()
        self._builder = threading.Thread(target=self._build, name="ModelLoader", daemon=True)
        self._builder.start()

    def _render_panel(self) -> None:
        key = (
            self._status,
            self._failed,
            self._notice,
            self._begun,
            self._pending,
            self._config.translation.target_lang,
            self._pipeline is not None,
            self._estimate,
            self.window.interaction_mode,
            self.tray.hidden.isChecked(),
        )
        if key == self._last_panel:
            return
        self._last_panel = key
        c = self._config
        t = self.panel.tr2
        # Closing the window must not quit SubGlass while it changes the model.
        self.panel.active = self._pipeline is not None or self._pending
        phase: Phase
        progress = None
        if self._failed:
            phase = "retry"
            title = t(
                "Не вдалося запустити субтитри",
                "Could not start captions",
                "Не удалось запустить субтитры",
            )
            action = t("Спробувати знову", "Try again", "Попробовать снова")
            error = self._error
            if isinstance(error, MemoryError):
                info = t(
                    "Закрийте зайві програми, щоб звільнити пам’ять.",
                    "Close some programs to free up memory.",
                    "Закройте лишние программы, чтобы освободить память.",
                )
            elif isinstance(error, ModelMissingError):
                cause = error.__cause__
                if isinstance(cause, OSError) and cause.errno == 28:
                    info = t(
                        "Звільніть місце на диску й повторіть завантаження.",
                        "Free up disk space and retry.",
                        "Освободите место на диске и повторите загрузку.",
                    )
                elif c.runtime.offline_mode:
                    info = t(
                        "Моделей немає. Вимкніть автономний режим і перезапустіть SubGlass.",
                        "Models missing. Turn off offline mode in config.toml and restart.",
                        "Моделей нет. Отключите автономный режим и перезапустите SubGlass.",
                    )
                else:
                    info = t(
                        "Перевірте з’єднання й місце на диску. Завантаження можна продовжити.",
                        "Check your connection and free disk space. You can resume the download.",
                        "Проверьте соединение и место на диске. Загрузку можно продолжить.",
                    )
            else:
                info = t(
                    "Відкрийте журнал у папці logs, щоб побачити деталі.",
                    "See the logs folder for details.",
                    "Откройте журнал в папке logs, чтобы увидеть подробности.",
                )
        elif not self._begun:
            phase = "setup"
            title = t(
                "Субтитри для звуку з комп’ютера",
                "Captions for your computer audio",
                "Субтитры для звука с компьютера",
            )
            source = {
                "en": t("англійською", "English", "на английском"),
                "uk": t("українською", "Ukrainian", "на украинском"),
                "ru": t("російською", "Russian", "на русском"),
                "auto": t(
                    "англійською, українською чи російською",
                    "English, Ukrainian or Russian",
                    "на английском, украинском или русском",
                ),
            }.get(c.translation.source_lang, c.translation.source_lang.upper())
            info = t(
                f"Увімкніть відео {source}. Мікрофон не потрібен.",
                f"Play a video in {source}. No microphone needed.",
                f"Включите видео {source}. Микрофон не нужен.",
            )
            if self._estimate and not c.runtime.offline_mode:
                info += t(
                    f" Одноразове завантаження моделей — близько {self._estimate} МБ.",
                    f" One-time model download of about {self._estimate} MB.",
                    f" Одноразовая загрузка моделей — около {self._estimate} МБ.",
                )
            else:
                info += t(
                    " Використовуємо моделі на цьому комп’ютері.",
                    " Using models on this computer.",
                    " Используем модели на этом компьютере.",
                )
            action = t("Увімкнути субтитри", "Start captions", "Включить субтитры")
        elif not self._pipeline or self._pending:
            phase = "loading"
            action = t("Підготовка…", "Preparing…", "Подготовка…")
            title = t("Готуємо субтитри", "Getting captions ready", "Готовим субтитры")
            progress_match = re.search(r"Downloading (.+?)/(.+): (\d+)%", self._notice)
            if progress_match:
                model = progress_match[1]
                progress = int(progress_match[3])
                task = (
                    t("Розпізнавання", "Speech recognition", "Распознавание")
                    if model.startswith(("faster-whisper", "parakeet"))
                    else (
                        t("Виявлення мовлення", "Voice detection", "Обнаружение речи")
                        if "silero" in model
                        else t("Переклад", "Translation", "Перевод")
                    )
                )
                info = f"{task} · {progress_match[2]} · {progress}%"
                title = t("Завантажуємо моделі", "Downloading models", "Загружаем модели")
            else:
                info = t(
                    "Перевіряємо файли та запускаємо моделі на вашому комп’ютері.",
                    "Checking files and starting models on your computer.",
                    "Проверяем файлы и запускаем модели на вашем компьютере.",
                )
        else:
            phase = "ready"
            title = t("Субтитри ввімкнено", "Captions are on", "Субтитры включены")
            local = c.runtime.offline_mode or not c.translation.mt_provider.startswith("cloud")
            info = (
                t(
                    "Відтворіть відео чи дзвінок. Наведіть мишу на блакитне слово, щоб відкрити "
                    "картку. Натисніть на картку, щоб закріпити її.",
                    "Play a video or call. Point at a blue word to open its card. "
                    "Click the card to pin it.",
                    "Включите видео или звонок. Наведите мышь на голубое слово, чтобы открыть "
                    "карточку. Нажмите на карточку, чтобы закрепить её.",
                )
                if local
                else t(
                    "Завершені фрази надсилаються хмарному перекладачу.",
                    "Final sentences are sent to your cloud translation service.",
                    "Готовые фразы отправляются облачному переводчику.",
                )
            )
            action = t("Призупинити", "Pause captions", "Приостановить")
            if self._status == "paused":
                phase = "paused"
                title = t("Субтитри на паузі", "Captions paused", "Субтитры на паузе")
                info = t(
                    "Щоб продовжити, натисніть кнопку або ",
                    "To resume, use the button or ",
                    "Чтобы продолжить, нажмите кнопку или ",
                ) + (c.ui.hotkey_pause or t("меню в треї", "the tray menu", "меню в трее"))
                action = t("Продовжити", "Resume captions", "Продолжить")
            elif self._status in ("error", "reconnecting"):
                phase = "reconnecting"
                title = t("Підключаємо звук", "Connecting to audio", "Подключаем звук")
                info = t(
                    "Перевірте пристрій відтворення Windows. Повторимо підключення автоматично.",
                    "Check the Windows output device. SubGlass reconnects automatically.",
                    "Проверьте устройство вывода Windows. Подключение повторится автоматически.",
                )
            elif self._status == "degraded":
                phase = "degraded"
                info = t(
                    "Працюємо на локальній резервній моделі.",
                    "Using a local fallback model.",
                    "Работаем на локальной резервной модели.",
                )
            elif self.tray.hidden.isChecked():
                title = t("Субтитри приховано", "Captions hidden", "Субтитры скрыты")
                info = t(
                    "Натисніть «Показати» або ", "Choose Show or press ", "Нажмите «Показать» или "
                ) + (c.ui.hotkey_hide or t("меню в треї", "the tray menu", "меню в трее"))
            elif self.window.interaction_mode == "interactive":
                info = t(
                    "Перетягніть субтитри, куди зручно. "
                    "Щоб змінити розмір, тягніть правий нижній кут.",
                    "Drag the captions where you want them. "
                    "Drag the lower right corner to resize them.",
                    "Перетащите субтитры, куда удобно. "
                    "Чтобы изменить размер, тяните правый нижний угол.",
                )
        self.panel.display(phase, title, info, action, progress)
        self.tray.paused.setEnabled(self._pipeline is not None)

    def report(self, event: PipelineHealthEvent) -> None:
        """Safe to call from any thread."""
        log_health(event)
        self._events.put(event)

    def _set_notice(self, text: str) -> None:
        if self._closing.is_set():
            raise InterruptedError("SubGlass is closing")
        self._notice = text

    def _build(self, paused: bool = False) -> None:
        try:
            if self._factory is None:
                self._factory = PipelineFactory(self._config, self.report, self._set_notice)
            self._set_notice("Loading models…")
            pipeline = self._factory.pipeline()
            if self._closing.is_set():
                return
            if paused:
                pipeline.pause()
            pipeline.start()
            with self._publish_lock:
                if self._closing.is_set():
                    pipeline.stop()
                    return
                self._pipeline = pipeline
            self._set_notice("")
            chosen = self._config.translation.target_lang
            if chosen != pipeline.translator.target_lang:  # picked in the tray while loading
                self._switch_language(chosen, self._switch_id)
        except Exception as error:
            if not self._closing.is_set():
                self._fail(error)

    def _fail(self, error: Exception) -> None:
        LOGGER.exception("startup failed", extra={"component": "overlay"})
        self._error = error
        self._failed = True
        if isinstance(error, ModelMissingError):
            self.report(PipelineHealthEvent("asr", "error", "MODEL_MISSING_OFFLINE", str(error)))

    def _tick(self) -> None:
        if panel_requested():
            self.panel.reveal()
        pipeline = self._pipeline
        if pipeline is not None and pipeline is not self._greeted:
            self._greeted = pipeline
            while self._unsaved:
                _edit_saved_config(self._unsaved.pop(0))
            pipeline.set_topic(topic_hint(self._config))
            pipeline.translator.lock_mode = self._config.glossary.lock_mode
            if self._save_first:

                def edit(saved: SubGlassConfig) -> None:
                    saved.runtime.setup_complete = True
                    saved.translation.target_lang = self._config.translation.target_lang

                _edit_saved_config(edit)
        while pipeline is not None:
            try:
                segment = pipeline.render_queue.get(0)
            except queue.Empty:
                break
            if (
                segment is not None
                and segment.target_lang != pipeline.translator.target_lang
                and segment.provider_id != "none:translation_failed"
                and not isinstance(pipeline.translator.provider, IdentityTranslationProvider)
            ):
                continue
            if segment is not None and self._state.apply(segment, now_ms()) and segment.is_final:
                self._latency_ms = segment.end_to_end_latency_ms
        while not self._events.empty():
            event = self._events.get()
            if event.code in _NOTIFY:
                uk, ru = _NOTIFY[event.code]
                self.tray.notify(self.panel.tr2(uk, event.message, ru))
            if event.code in ("LANGUAGE_CHANGED", "LANGUAGE_FAILED"):
                if event.code == "LANGUAGE_CHANGED":
                    self._state = SubtitleState(
                        self._config.ui.max_visible_utterances, self._config.ui.subtitle_ttl_ms
                    )
                self._settle_language()
            if event.code == "SPEECH_FAILED":
                self.panel.relabel()
        status = self._current_status()
        if status != self._status:
            self._status = status
            self.tray.set_status(status)
        payload = OverlayRenderPayload(
            self._state.visible(now_ms()), status, self.window.interaction_mode, self._latency_ms
        )
        self._render_panel()
        self.window.card_language = card_language(
            self._config.translation.target_lang, self._config.runtime.ui_language
        )
        waiting = not self._pipeline or self._pending
        notice = (
            f"{self.panel.title.text()}. {self.panel.info.text()}"
            if waiting and not self.panel.isVisible()
            else ""
        )
        if not payload.utterances and self.window.interaction_mode == "interactive":
            notice = self.panel.tr2(
                "Перетягніть субтитри сюди", "Drag captions here", "Перетащите субтитры сюда"
            )
        self.window.show_payload(payload, notice)
        self.window.follow_mouse(QCursor.pos())

    def _current_status(self) -> StatusBadge:
        if self._failed:
            return "error"
        pipeline = self._pipeline
        return pipeline.status if pipeline else "reconnecting"

    def toggle_interactive(self) -> None:
        interactive = self.window.interaction_mode != "interactive"
        self.window.set_interaction_mode("interactive" if interactive else "click_through")
        if interactive and not self.window.isVisible():
            self.window.show()
            self._hidden = False
            self.tray.hidden.setChecked(False)
        self.tray.interactive.setChecked(interactive)
        self.panel.reflect(interactive, self.tray.hidden.isChecked())

    def toggle_pause(self) -> None:
        pipeline = self._pipeline
        if pipeline is not None:
            pipeline.resume() if pipeline.status == "paused" else pipeline.pause()
        self.tray.paused.setChecked(pipeline is not None and pipeline.status == "paused")

    def toggle_hidden(self) -> None:
        self._hidden = not self._hidden
        self.window.setVisible(not self._hidden)
        self.tray.hidden.setChecked(self._hidden)
        self.panel.reflect(
            self.window.interaction_mode == "interactive", self.tray.hidden.isChecked()
        )

    def set_bilingual(self, enabled: bool) -> None:
        mode: LockMode = "bilingual_gloss" if enabled else "exact"
        self._config.glossary.lock_mode = mode
        self.panel.gloss.setChecked(enabled)
        self.tray.bilingual.blockSignals(True)
        self.tray.bilingual.setChecked(enabled)
        self.tray.bilingual.blockSignals(False)
        if pipeline := self._pipeline:
            pipeline.translator.lock_mode = mode

        def edit(saved: SubGlassConfig) -> None:
            saved.glossary.lock_mode = mode

        _edit_saved_config(edit)

    def set_hidden_from_share(self, hidden: bool) -> None:
        if not self._hide_from_share(hidden):
            return

        def edit(saved: SubGlassConfig) -> None:
            saved.ui.hide_from_screen_share = hidden

        _edit_saved_config(edit)

    def _hide_from_share(self, hidden: bool) -> bool:
        """Never leave the box ticked when the subtitles are in fact visible to others."""
        done = hide_from_capture(int(self.window.winId()), hidden)
        for card in self.window.findChildren(Card):
            hide_from_capture(int(card.winId()), hidden)
        if not done:
            self.tray.hide_from_share.setChecked(not hidden)
            text = "Windows refused to change this. Others see the subtitles when you share."
            self.report(PipelineHealthEvent("overlay", "warning", "SCREEN_SHARE_VISIBLE", text))
        return done

    def set_spoken(self, language: str) -> None:
        def edit(config: SubGlassConfig) -> None:
            config.translation.source_lang = language

        self._change_speech(edit)

    def set_model(self, name: str) -> None:
        profile = resolve_profile(self._config.asr.profile)
        self._change_speech(lambda config: choose_model(config, name, profile))

    def set_only_cards(self, enabled: bool) -> None:
        def edit(config: SubGlassConfig) -> None:
            config.translation.translate_uk_ru = not enabled

        self._change_speech(edit)

    def _change_speech(self, edit: Callable[[SubGlassConfig], None]) -> None:
        """Use new settings that need other models. They are saved once those models work."""
        before = self._config.model_copy(deep=True)
        edit(self._config)
        self._unsaved.append(edit)
        self.panel.relabel()
        if self._pipeline is None:
            self._estimate_size()
            self._last_panel = ()
            return
        self._pending = True
        self._render_panel()  # no second change before this one is done
        threading.Thread(target=self._reload, args=(before,), daemon=True).start()

    def _reload(self, before: SubGlassConfig) -> None:
        """Download with the old captions still on, then free the old models and load the new."""
        with self._switch_lock:
            assert self._factory is not None
            try:
                self._factory.download()
            except Exception:
                if self._closing.is_set():
                    return
                before.translation.target_lang = self._config.translation.target_lang
                before.asr.topic = self._config.asr.topic
                self._config.asr, self._config.translation = before.asr, before.translation
                self._unsaved.clear()
                LOGGER.exception("model change failed", extra={"component": "asr"})
                text = "Could not load this model. Kept the previous one."
                self.report(PipelineHealthEvent("asr", "error", "SPEECH_FAILED", text))
            else:
                old, self._pipeline = self._pipeline, None
                assert old is not None
                paused = old.status == "paused"
                old.stop()
                old.translator.switch(IdentityTranslationProvider(), "")  # frees its models too
                self._greeted = old = None
                self._build(paused)
            self._notice = ""
            self._pending = False

    def set_language(self, language: str) -> None:
        self._config.translation.target_lang = language
        self.panel.choose(language)
        self._switch_id += 1
        if self._pipeline is not None:
            self._pending = True
            threading.Thread(
                target=self._switch_language, args=(language, self._switch_id), daemon=True
            ).start()
        elif not self._begun or self._failed:
            self._estimate_size()
            self._last_panel = ()
        if language in self.tray.languages:
            self.tray.languages[language].setChecked(True)

    def _settle_language(self) -> None:
        """Show and save the language in use. Only the UI thread writes the config file."""
        language = self._config.translation.target_lang
        self.panel.choose(language)
        current = self.tray.languages.get(language)
        if current is not None:
            current.setChecked(True)

        def edit(saved: SubGlassConfig) -> None:
            saved.translation.target_lang = language

        _edit_saved_config(edit)

    def _switch_language(self, language: str, request: int) -> None:
        with self._switch_lock:
            if self._closing.is_set() or request != self._switch_id or self._pipeline is None:
                return
            assert self._factory is not None
            translator = self._pipeline.translator
            try:
                provider = self._factory.provider(language)
                others = self._factory.others(language)
            except Exception:
                if self._closing.is_set() or request != self._switch_id:
                    return
                self._config.translation.target_lang = translator.target_lang
                LOGGER.exception("language switch failed", extra={"component": "translator"})
                self.report(
                    PipelineHealthEvent(
                        "translator",
                        "error",
                        "LANGUAGE_FAILED",
                        "Could not load this language. Kept the previous language.",
                    )
                )
            else:
                if not self._closing.is_set() and request == self._switch_id:
                    translator.switch(provider, language, others)
                    self._factory.forget_unused()
                    self.report(
                        PipelineHealthEvent("translator", "info", "LANGUAGE_CHANGED", language)
                    )
            finally:
                if request == self._switch_id:
                    self._notice = ""
                    self._pending = False

    def quit(self) -> None:
        application = QApplication.instance()
        assert application is not None
        application.quit()

    def shutdown(self) -> None:
        if self._closing.is_set():
            return
        with self._publish_lock:
            self._closing.set()
        self.panel.hide()
        if self._save_style.isActive():
            self._save_style.stop()
            self._write_style()
        self._timer.stop()
        if pipeline := self._pipeline:
            pipeline.stop()
        self._hotkeys.unregister_all()
        application = QApplication.instance()
        assert application is not None
        application.removeNativeEventFilter(self._hotkeys)
        self.tray.icon.hide()
        placement = self.window.placement()

        def edit(saved: SubGlassConfig) -> None:
            saved.overlay = placement

        _edit_saved_config(edit)


def _edit_saved_config(edit: Callable[[SubGlassConfig], None]) -> None:
    """Change the file, not the session config, which may hold command line overrides."""
    saved = load_config()
    edit(saved)
    save_config(saved)


def log_unhandled(
    kind: type[BaseException], error: BaseException, trace: TracebackType | None
) -> None:
    """Without a custom hook PyQt aborts the whole process when a slot raises."""
    LOGGER.error("unhandled error", exc_info=(kind, error, trace), extra={"component": "overlay"})


def run(
    profile: str | None = None,
    source_lang: str | None = None,
    target_lang: str | None = None,
    offline: bool = False,
) -> int:
    if not is_first_instance():  # a second copy would run without its hotkeys
        request_panel()
        return 0
    enable_per_monitor_dpi_v2()
    set_application_identity()
    application = QApplication(sys.argv[:1])
    application.setApplicationName("SubGlass")
    if hints := application.styleHints():
        hints.setColorScheme(Qt.ColorScheme.Dark)  # or a light title bar sits on the dark window
    application.setQuitOnLastWindowClosed(False)

    early_events: list[PipelineHealthEvent] = []
    config = load_config(early_events.append)
    if profile:
        config.asr.profile = profile  # type: ignore[assignment]  # argparse limits the choices
    if source_lang:
        config.translation.source_lang = source_lang
    if target_lang:
        config.translation.target_lang = target_lang
    if offline:
        config.runtime.offline_mode = True
    setup_logging(config)
    sys.excepthook = log_unhandled

    app = SubGlassApp(config, early_events)
    set_taskbar_identity(
        int(app.panel.winId()),
        f'"{sys.executable}" -m subglass',
        f"{asset_path('assets/icons/subglass_tray.ico')},0",
    )
    # Python handles Ctrl+C only between bytecodes; the UI timer gives it that chance.
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    if profile or source_lang or target_lang or offline:
        app.panel.reveal()
        app.start()
    else:
        app.open()
    code = application.exec()
    app.shutdown()
    return code
