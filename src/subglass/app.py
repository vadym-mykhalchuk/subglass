"""The running program: the windows, what every button does and what happens in the background.

How sound becomes a subtitle, in short (`pipeline/orchestrator.py` has the details):

    Windows sound -> phrases -> recognised text -> glossary and translation -> `render_queue`

All of that runs in the threads of `Pipeline`. This module stays on the UI thread. Thirty times a
second `SubGlassApp._tick` takes the finished text out of the queue and draws it. Models load in
threads of their own, so the windows never freeze.
"""

from __future__ import annotations

import os
import queue
import signal
import sys
import threading
from collections.abc import Callable
from types import TracebackType

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QCursor, QIcon
from PyQt6.QtWidgets import QApplication, QSystemTrayIcon

from subglass.asr.topics import topic_hint
from subglass.config.loader import asset_path, data_dir, load_config, saved_settings
from subglass.config.models_store import (
    ModelMissingError,
    ModelsStore,
    choose_model,
    required_models,
)
from subglass.config.schema import SubGlassConfig
from subglass.contracts.models import (
    LockMode,
    OverlayRenderPayload,
    PipelineHealthEvent,
    StatusBadge,
    TranslationSegment,
    now_ms,
)
from subglass.mt.base import IdentityTranslationProvider
from subglass.observability.logging import LOGGER, log_health, setup_logging
from subglass.pipeline.factory import PipelineFactory, resolve_profile
from subglass.pipeline.orchestrator import Pipeline
from subglass.ui.card import Card
from subglass.ui.overlay_state import SubtitleState, card_language
from subglass.ui.overlay_window import OverlayWindow
from subglass.ui.panel import Panel, brand_icon
from subglass.ui.panel_text import PanelState, describe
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


class SubGlassApp:
    """Owns the UI. Worker threads talk to it only through queues it polls."""

    def __init__(self, config: SubGlassConfig, early_events: list[PipelineHealthEvent]) -> None:
        self._config = config
        # Loading and running.
        self._factory: PipelineFactory | None = None
        self._pipeline: Pipeline | None = None
        self._greeted: Pipeline | None = None  # the pipeline that already has the UI settings
        self._begun = False  # the user has pressed "Start captions"
        self._pending = False  # the models or the language are being changed
        self._error: Exception | None = None  # why the start failed
        self._notice = "Starting…"
        self._estimate = 0  # MB that the first start has to download
        # Settings that wait until they are known to work.
        self._unsaved: list[Callable[[SubGlassConfig], None]] = []
        self._save_first = False
        # Threads. A newer change of the language makes the older ones give up.
        self._switch_lock = threading.RLock()
        self._switch_id = 0
        self._publish_lock = threading.Lock()  # no pipeline may appear after `shutdown()`
        self._closing = threading.Event()
        self._events: queue.SimpleQueue[PipelineHealthEvent] = queue.SimpleQueue()
        # What is on the screen now.
        self._status: StatusBadge = "reconnecting"
        self._latency_ms = 0.0
        self._hidden = False
        self._shown: PanelState | None = None
        self._state = SubtitleState(config.ui.max_visible_utterances, config.ui.subtitle_ttl_ms)

        icon = brand_icon()
        self.window = OverlayWindow(config.ui, config.overlay)
        self.window.ui_language = config.runtime.ui_language
        self.panel = Panel(config, icon, resolve_profile(config.asr.profile))
        self.panel.tray_available = QSystemTrayIcon.isSystemTrayAvailable
        self._connect_panel()
        self.tray = self._make_tray(icon)
        self.window.tray_menu = self.tray.menu
        interactive = config.ui.interaction_mode == "interactive"
        self.panel.reflect(interactive, False)
        self.tray.interactive.setChecked(interactive)
        self._bind_hotkeys()

        for event in early_events:
            self.report(event)
        if config.ui.hide_from_screen_share:
            self._hide_from_share(True)
        self._timer = QTimer()
        self._timer.timeout.connect(self._tick)
        self._timer.start(UI_TICK_MS)

    def _connect_panel(self) -> None:
        """Tell every control of the panel what it does."""
        panel = self.panel
        panel.primary_clicked.connect(self._primary)
        panel.exit_requested.connect(self.quit)
        panel.language_changed.connect(self.set_language)
        panel.topic_changed.connect(self._topic)
        panel.spoken_changed.connect(self.set_spoken)
        panel.model_changed.connect(self.set_model)
        panel.only_cards.clicked.connect(self.set_only_cards)
        panel.locale_changed.connect(self._locale)
        panel.move_button.clicked.connect(self.toggle_interactive)
        panel.hide_subs.clicked.connect(self.toggle_hidden)
        panel.gloss.clicked.connect(self.set_bilingual)
        panel.folder.clicked.connect(lambda: os.startfile(data_dir()))
        panel.style_changed.connect(self._style)
        # A slider moves dozens of times a second. The file is written once it rests.
        self._save_style = QTimer(panel)
        self._save_style.setSingleShot(True)
        self._save_style.timeout.connect(self._write_style)

    def _make_tray(self, icon: QIcon) -> SystemTrayController:
        """Its menu does the same as the panel, so SubGlass can be used with the panel closed."""
        return SystemTrayController(
            icon,
            self._config,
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

    def _bind_hotkeys(self) -> None:
        """Another program may own a hotkey. The one that was free goes into the config."""
        self._hotkeys = GlobalHotkeyManager(self.report)
        app = QApplication.instance()
        assert app is not None
        app.installNativeEventFilter(self._hotkeys)
        ui, bind = self._config.ui, self._hotkeys.bind
        ui.hotkey_toggle_interactive = bind(
            ui.hotkey_toggle_interactive, "S", self.toggle_interactive
        )
        ui.hotkey_pause = bind(ui.hotkey_pause, "P", self.toggle_pause)
        ui.hotkey_hide = bind(ui.hotkey_hide, "H", self.toggle_hidden)
        self.tray.relabel()
        self.panel.relabel()

    # --- start -----------------------------------------------------------------------------

    def open(self) -> None:
        """Show the panel. On the first run wait for the button, later start at once."""
        self.panel.reveal()
        if self._config.runtime.setup_complete:
            self.start()
        else:
            self._estimate_size()
            self._render_panel()

    def _estimate_size(self) -> None:
        """Find out how much the first start has to download. The welcome text says it."""
        profile = resolve_profile(self._config.asr.profile)
        try:
            size = ModelsStore().missing_bytes(required_models(self._config, profile))
            self._estimate = (size + 999999) // 1000000
        except KeyError, OSError:
            self._estimate = 0

    def _primary(self) -> None:
        """The big button of the panel: start, try again after a failure, pause or resume."""
        if self._pipeline is None:
            self._save_first = True
            self.start()
        else:
            self.toggle_pause()

    def start(self) -> None:
        """Load the models in a thread of their own. Does nothing while they load or already run."""
        if self._begun and self._error is None:
            return
        self._error = None
        self._begun = True
        self._notice = "Loading models…"
        if not self.tray.hidden.isChecked():
            self.window.show()
        self._render_panel()
        self._builder = threading.Thread(target=self._build, name="ModelLoader", daemon=True)
        self._builder.start()

    def _build(self, paused: bool = False) -> None:
        """Load the models and start the pipeline. Runs off the UI thread."""
        try:
            # Made once: later pipelines reuse the translation models that the factory remembers.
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
        """Call it inside `except`, so that the log gets the whole traceback."""
        LOGGER.exception("startup failed", extra={"component": "overlay"})
        self._error = error
        if isinstance(error, ModelMissingError):
            self.report(PipelineHealthEvent("asr", "error", "MODEL_MISSING_OFFLINE", str(error)))

    def _set_notice(self, text: str) -> None:
        """The loader calls this all the time, so it is also where a download stops on exit."""
        if self._closing.is_set():
            raise InterruptedError("SubGlass is closing")
        self._notice = text

    def report(self, event: PipelineHealthEvent) -> None:
        """Safe to call from any thread."""
        log_health(event)
        self._events.put(event)

    # --- thirty times a second -------------------------------------------------------------

    def _tick(self) -> None:
        """The only place where the work of the other threads reaches the windows."""
        if panel_requested():  # somebody has started SubGlass a second time
            self.panel.reveal()
        if pipeline := self._pipeline:
            self._greet(pipeline)
            self._take_subtitles(pipeline)
        self._handle_events()
        status = self._current_status()
        if status != self._status:
            self._status = status
            self.tray.set_status(status)
        self._render_panel()
        self._show_subtitles()
        self.window.follow_mouse(QCursor.pos())

    def _greet(self, pipeline: Pipeline) -> None:
        """Once per pipeline: save what it has proven to work, hand over what changed meanwhile."""
        if pipeline is self._greeted:
            return
        self._greeted = pipeline
        while self._unsaved:
            with saved_settings() as saved:
                self._unsaved.pop(0)(saved)
        pipeline.set_topic(topic_hint(self._config))
        pipeline.translator.lock_mode = self._config.glossary.lock_mode
        if self._save_first:
            with saved_settings() as saved:
                saved.runtime.setup_complete = True
                saved.translation.target_lang = self._config.translation.target_lang

    def _take_subtitles(self, pipeline: Pipeline) -> None:
        """Move everything that is ready from the pipeline into the lines on the screen."""
        while True:
            try:
                segment = pipeline.render_queue.get(0)
            except queue.Empty:
                return
            if segment is None or self._is_outdated(segment, pipeline):
                continue
            if self._state.apply(segment, now_ms()) and segment.is_final:
                self._latency_ms = segment.end_to_end_latency_ms

    @staticmethod
    def _is_outdated(segment: TranslationSegment, pipeline: Pipeline) -> bool:
        """It was translated into the language before the last change of the language."""
        translator = pipeline.translator
        return (
            segment.target_lang != translator.target_lang
            and segment.provider_id != "none:translation_failed"
            and not isinstance(translator.provider, IdentityTranslationProvider)
        )

    def _handle_events(self) -> None:
        """Show what other threads reported, and finish the changes they made."""
        while not self._events.empty():
            event = self._events.get()
            if event.code in _NOTIFY:
                uk, ru = _NOTIFY[event.code]
                self.tray.notify(self.panel.tr2(uk, event.message, ru))
            if event.code == "LANGUAGE_CHANGED":  # the lines in the old language go away
                ui = self._config.ui
                self._state = SubtitleState(ui.max_visible_utterances, ui.subtitle_ttl_ms)
            if event.code in ("LANGUAGE_CHANGED", "LANGUAGE_FAILED"):
                self._settle_language()
            if event.code == "SPEECH_FAILED":
                self.panel.relabel()

    def _current_status(self) -> StatusBadge:
        """What the tray and the badge show. A failure to start comes before anything else."""
        if self._error:
            return "error"
        pipeline = self._pipeline
        return pipeline.status if pipeline else "reconnecting"

    def _render_panel(self) -> None:
        """Touch the widgets only when something that they show has changed."""
        state = self._panel_state()
        if state == self._shown:
            return
        self._shown = state
        # Closing the window must not quit SubGlass while it changes the model.
        self.panel.active = state.running or state.pending
        self.panel.display(describe(state))
        self.tray.paused.setEnabled(state.running)

    def _panel_state(self) -> PanelState:
        """Collect in one place everything that the words of the panel depend on."""
        config = self._config
        offline = config.runtime.offline_mode
        return PanelState(
            ui_language=config.runtime.ui_language,
            source_lang=config.translation.source_lang,
            target_lang=config.translation.target_lang,
            status=self._status,
            begun=self._begun,
            running=self._pipeline is not None,
            pending=self._pending,
            error=self._error,
            notice=self._notice,
            estimate_mb=self._estimate,
            offline=offline,
            cloud=config.translation.mt_provider.startswith("cloud") and not offline,
            hidden=self.tray.hidden.isChecked(),
            interactive=self.window.interaction_mode == "interactive",
            hotkey_pause=config.ui.hotkey_pause,
            hotkey_hide=config.ui.hotkey_hide,
        )

    def _show_subtitles(self) -> None:
        """Give the window the lines whose time is not over, or a notice in their place."""
        mode = self.window.interaction_mode
        lines = self._state.visible(now_ms())
        self.window.card_language = card_language(
            self._config.translation.target_lang, self._config.runtime.ui_language
        )
        notice = ""
        waiting = not self._pipeline or self._pending
        if waiting and not self.panel.isVisible():  # nobody sees the progress in the panel
            notice = f"{self.panel.title.text()}. {self.panel.info.text()}"
        if not lines and mode == "interactive":
            notice = self.panel.tr2(
                "Перетягніть субтитри сюди", "Drag captions here", "Перетащите субтитры сюда"
            )
        payload = OverlayRenderPayload(lines, self._status, mode, self._latency_ms)
        self.window.show_payload(payload, notice)

    # --- buttons, hotkeys and the tray -----------------------------------------------------

    def toggle_interactive(self) -> None:
        """Switch between subtitles that let the mouse through and ones it can move and resize."""
        interactive = self.window.interaction_mode != "interactive"
        self.window.set_interaction_mode("interactive" if interactive else "click_through")
        if interactive and not self.window.isVisible():
            self.window.show()
            self._hidden = False
            self.tray.hidden.setChecked(False)
        self.tray.interactive.setChecked(interactive)
        self.panel.reflect(interactive, self.tray.hidden.isChecked())

    def toggle_pause(self) -> None:
        """Stop listening or go on. The models stay in memory."""
        pipeline = self._pipeline
        if pipeline is not None:
            pipeline.resume() if pipeline.status == "paused" else pipeline.pause()
        self.tray.paused.setChecked(pipeline is not None and pipeline.status == "paused")

    def toggle_hidden(self) -> None:
        """Hide the subtitles or show them again. Recognition goes on meanwhile."""
        self._hidden = not self._hidden
        self.window.setVisible(not self._hidden)
        self.tray.hidden.setChecked(self._hidden)
        self.panel.reflect(self.window.interaction_mode == "interactive", self._hidden)

    def set_bilingual(self, enabled: bool) -> None:
        """Turn the translations in brackets on or off, as in "closure (замикання)"."""
        mode: LockMode = "bilingual_gloss" if enabled else "exact"
        self._config.glossary.lock_mode = mode
        self.panel.gloss.setChecked(enabled)
        self.tray.bilingual.setChecked(enabled)
        if pipeline := self._pipeline:
            pipeline.translator.lock_mode = mode
        with saved_settings() as saved:
            saved.glossary.lock_mode = mode

    def set_hidden_from_share(self, hidden: bool) -> None:
        """Keep the subtitles out of screen sharing. Saved only if Windows really did it."""
        if self._hide_from_share(hidden):
            with saved_settings() as saved:
                saved.ui.hide_from_screen_share = hidden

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

    def _locale(self, language: str) -> None:
        """Another language of the interface."""
        self._config.runtime.ui_language = language  # type: ignore[assignment]
        self.window.ui_language = language
        self.tray.relabel()
        with saved_settings() as saved:
            saved.runtime.ui_language = self._config.runtime.ui_language

    def _topic(self, topic: str) -> None:
        """Another subject of the talk. Whisper gets it as a hint."""
        self._config.asr.topic = topic  # type: ignore[assignment]
        if pipeline := self._pipeline:
            pipeline.set_topic(topic_hint(self._config))
        with saved_settings() as saved:
            saved.asr.topic = self._config.asr.topic

    def _style(self, size: int, opacity: int) -> None:
        """Another text size or opacity of the subtitles."""
        ui = self._config.ui
        ui.font_size_pt = size
        ui.opacity = opacity / 100
        self.window.set_appearance(ui)
        self._save_style.start(300)

    def _write_style(self) -> None:
        """The sliders have come to rest, so save where they stand."""
        with saved_settings() as saved:
            saved.ui.font_size_pt = self._config.ui.font_size_pt
            saved.ui.opacity = self._config.ui.opacity

    # --- another model or language of the speech -------------------------------------------

    def set_spoken(self, language: str) -> None:
        """Another language of the video."""

        def edit(config: SubGlassConfig) -> None:
            config.translation.source_lang = language

        self._change_speech(edit)

    def set_model(self, name: str) -> None:
        """Another recogniser, named as in `MODELS` of the panel."""
        profile = resolve_profile(self._config.asr.profile)
        self._change_speech(lambda config: choose_model(config, name, profile))

    def set_only_cards(self, enabled: bool) -> None:
        """Leave Ukrainian and Russian speech untranslated, with cards for its terms."""

        def edit(config: SubGlassConfig) -> None:
            config.translation.translate_uk_ru = not enabled

        self._change_speech(edit)

    def _change_speech(self, edit: Callable[[SubGlassConfig], None]) -> None:
        """Use new settings that need other models. They are saved once those models work."""
        before = self._config.model_copy(deep=True)
        edit(self._config)
        self._unsaved.append(edit)
        self.panel.relabel()
        if self._pipeline is None:  # nothing to reload yet, only the size of the download changes
            self._estimate_size()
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
                self._undo_speech(before)
            else:
                self._replace_pipeline()
            self._notice = ""
            self._pending = False

    def _undo_speech(self, before: SubGlassConfig) -> None:
        """Go back to the settings that the running pipeline has."""
        # The language of the subtitles and the topic do not depend on this model. Keep them.
        before.translation.target_lang = self._config.translation.target_lang
        before.asr.topic = self._config.asr.topic
        self._config.asr, self._config.translation = before.asr, before.translation
        self._unsaved.clear()
        LOGGER.exception("model change failed", extra={"component": "asr"})
        text = "Could not load this model. Kept the previous one."
        self.report(PipelineHealthEvent("asr", "error", "SPEECH_FAILED", text))

    def _replace_pipeline(self) -> None:
        """Free the old models, then load the new ones."""
        old, self._pipeline = self._pipeline, None
        assert old is not None
        # The new pipeline starts paused if the old one was.
        paused = old.status == "paused"
        old.stop()
        old.translator.switch(IdentityTranslationProvider(), "")  # frees its models too
        self._greeted = old = None  # two sets of models do not fit into the memory of a laptop
        self._build(paused)

    # --- another language of the subtitles -------------------------------------------------

    def set_language(self, language: str) -> None:
        """Another language of the subtitles. Both the panel and the tray call this."""
        self._config.translation.target_lang = language
        self.panel.choose(language)
        self._switch_id += 1
        if self._pipeline is not None:
            self._pending = True
            threading.Thread(
                target=self._switch_language, args=(language, self._switch_id), daemon=True
            ).start()
        elif not self._begun or self._error:
            self._estimate_size()
        if language in self.tray.languages:
            self.tray.languages[language].setChecked(True)

    def _switch_language(self, language: str, request: int) -> None:
        """Load the translator in this thread. Meanwhile the old one keeps working."""
        with self._switch_lock:
            if self._is_stale(request) or self._pipeline is None:
                return
            assert self._factory is not None
            translator = self._pipeline.translator
            try:
                # May take a minute if this model has to be downloaded first.
                provider = self._factory.provider(language)
                others = self._factory.others(language)
            except Exception:
                if self._is_stale(request):
                    return
                self._config.translation.target_lang = translator.target_lang
                LOGGER.exception("language switch failed", extra={"component": "translator"})
                text = "Could not load this language. Kept the previous language."
                self.report(PipelineHealthEvent("translator", "error", "LANGUAGE_FAILED", text))
            else:
                if not self._is_stale(request):
                    translator.switch(provider, language, others)
                    self._factory.forget_unused()
                    self.report(
                        PipelineHealthEvent("translator", "info", "LANGUAGE_CHANGED", language)
                    )
            finally:
                if request == self._switch_id:
                    self._notice = ""
                    self._pending = False

    def _is_stale(self, request: int) -> bool:
        """The user has picked another language since, or is quitting."""
        return self._closing.is_set() or request != self._switch_id

    def _settle_language(self) -> None:
        """Show and save the language in use. Only the UI thread writes the config file."""
        language = self._config.translation.target_lang
        self.panel.choose(language)
        current = self.tray.languages.get(language)
        if current is not None:
            current.setChecked(True)
        with saved_settings() as saved:
            saved.translation.target_lang = language

    # --- exit ------------------------------------------------------------------------------

    def quit(self) -> None:
        """Leave the event loop of Qt. `run()` then calls `shutdown()`."""
        application = QApplication.instance()
        assert application is not None
        application.quit()

    def shutdown(self) -> None:
        """Stop the threads, let go of the hotkeys and remember where the subtitles were."""
        if self._closing.is_set():
            return
        with self._publish_lock:
            self._closing.set()
        self.panel.hide()
        # Settings that still wait for the sliders to rest.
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
        with saved_settings() as saved:
            saved.overlay = self.window.placement()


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
    """Start SubGlass and return its exit code. The arguments hold for this session only."""
    if not is_first_instance():  # a second copy would run without its hotkeys
        request_panel()
        return 0
    # Windows has to know these two before the first window appears.
    enable_per_monitor_dpi_v2()
    set_application_identity()
    application = QApplication(sys.argv[:1])
    application.setApplicationName("SubGlass")
    if hints := application.styleHints():
        hints.setColorScheme(Qt.ColorScheme.Dark)  # or a light title bar sits on the dark window
    application.setQuitOnLastWindowClosed(False)

    # The config file, and over it what the command line says.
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

    # The windows. From here on everything happens inside `exec()`.
    app = SubGlassApp(config, early_events)
    set_taskbar_identity(
        int(app.panel.winId()),
        f'"{sys.executable}" -m subglass',
        f"{asset_path('assets/icons/subglass_tray.ico')},0",
    )
    # Python handles Ctrl+C only between bytecodes; the UI timer gives it that chance.
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    # Whoever starts it with options wants captions now, not the welcome screen.
    if profile or source_lang or target_lang or offline:
        app.panel.reveal()
        app.start()
    else:
        app.open()
    code = application.exec()
    app.shutdown()
    return code
