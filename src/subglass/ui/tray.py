"""Tray icon: full control even when a global hotkey is taken."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from PyQt6.QtCore import QObject, Qt
from PyQt6.QtGui import QAction, QActionGroup, QIcon
from PyQt6.QtWidgets import QMenu, QSystemTrayIcon

from subglass.config.schema import SubGlassConfig
from subglass.contracts.models import StatusBadge
from subglass.ui.panel import LANGUAGES


class SystemTrayController(QObject):
    def __init__(
        self,
        icon: QIcon,
        config: SubGlassConfig,
        languages: Sequence[str],
        on_interactive: Callable[[], None],
        on_pause: Callable[[], None],
        on_hide: Callable[[], None],
        on_bilingual: Callable[[bool], None],
        on_hide_from_share: Callable[[bool], None],
        on_language: Callable[[str], None],
        on_open_folder: Callable[[], None],
        on_quit: Callable[[], None],
        on_open: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self.menu = QMenu()
        self.menu.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        self._config = config
        self.open_panel = self.menu.addAction("SubGlass", on_open) if on_open else None
        if self.open_panel:
            self.menu.setDefaultAction(self.open_panel)
            self.menu.addSeparator()
        ui = config.ui
        self.interactive = self._toggle(
            f"Interactive mode\t{ui.hotkey_toggle_interactive}", on_interactive
        )
        self.paused = self._toggle(f"Pause\t{ui.hotkey_pause}", on_pause)
        self.hidden = self._toggle(f"Hide subtitles\t{ui.hotkey_hide}", on_hide)
        self.menu.addSeparator()
        self.bilingual = QAction("Show Ukrainian gloss: closure (замикання)", self.menu)
        self.bilingual.setCheckable(True)
        self.bilingual.setChecked(config.glossary.lock_mode == "bilingual_gloss")
        self.bilingual.toggled.connect(on_bilingual)
        self.menu.addAction(self.bilingual)
        self.hide_from_share = QAction("Hide from screen sharing", self.menu)
        self.hide_from_share.setCheckable(True)
        self.hide_from_share.setChecked(ui.hide_from_screen_share)
        self.hide_from_share.triggered.connect(on_hide_from_share)
        self.menu.addAction(self.hide_from_share)
        language_menu = self.menu.addMenu("Subtitle language")
        assert language_menu is not None
        group = QActionGroup(language_menu)
        self.languages: dict[str, QAction] = {}
        for language in languages:
            action = QAction(LANGUAGES.get(language, language), group)
            action.setCheckable(True)
            action.setChecked(language == config.translation.target_lang)
            action.triggered.connect(lambda _checked, lang=language: on_language(lang))
            language_menu.addAction(action)
            self.languages[language] = action
        self.folder = self.menu.addAction("Open settings and logs folder", on_open_folder)
        self.menu.addSeparator()
        self.quit_action = self.menu.addAction("Quit", on_quit)
        self.language_menu = language_menu
        self.relabel()
        self.icon = QSystemTrayIcon(icon)
        self.icon.setContextMenu(self.menu)
        if on_open:
            self.icon.activated.connect(
                lambda reason: (
                    on_open() if reason == QSystemTrayIcon.ActivationReason.Trigger else None
                )
            )
        self.set_status("reconnecting")
        self.icon.show()

    def relabel(self) -> None:
        uk = self._config.runtime.ui_language == "uk"
        ui = self._config.ui
        if self.open_panel:
            self.open_panel.setText("Відкрити SubGlass" if uk else "Open SubGlass")
        self.interactive.setText(
            ("Перемістити" if uk else "Move subtitles") + "\t" + ui.hotkey_toggle_interactive
        )
        self.paused.setText(("Пауза" if uk else "Pause") + "\t" + ui.hotkey_pause)
        self.hidden.setText(("Сховати" if uk else "Hide subtitles") + "\t" + ui.hotkey_hide)
        self.bilingual.setText("Пояснення термінів" if uk else "Ukrainian definitions")
        self.hide_from_share.setText(
            "Приховати під час показу екрана" if uk else "Hide from screen sharing"
        )
        self.language_menu.setTitle("Мова субтитрів" if uk else "Caption language")
        if self.folder:
            self.folder.setText("Файли й журнали" if uk else "Files and logs")
        if self.quit_action:
            self.quit_action.setText("Вийти" if uk else "Quit")

    def _toggle(self, text: str, slot: Callable[[], None]) -> QAction:
        action = QAction(text, self.menu)
        action.setCheckable(True)
        action.triggered.connect(lambda _checked: slot())
        self.menu.addAction(action)
        return action

    def set_status(self, status: StatusBadge) -> None:
        titles = {
            "listening": "Активно",
            "paused": "Пауза",
            "reconnecting": "Підключення",
            "error": "Перевірте звук",
            "degraded": "Резервна модель",
        }
        text = titles[status] if self._config.runtime.ui_language == "uk" else status.capitalize()
        self.icon.setToolTip(f"SubGlass · {text}")

    def notify(self, message: str) -> None:
        self.icon.showMessage("SubGlass", message, QSystemTrayIcon.MessageIcon.Warning)
