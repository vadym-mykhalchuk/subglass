"""Tray icon: full control even when a global hotkey is taken."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from PyQt6.QtCore import QObject, Qt
from PyQt6.QtGui import QAction, QActionGroup, QIcon
from PyQt6.QtWidgets import QMenu, QSystemTrayIcon

from subglass.config.schema import SubGlassConfig
from subglass.contracts.models import StatusBadge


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
    ) -> None:
        super().__init__()
        self.menu = QMenu()
        self.menu.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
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
            action = QAction(language, group)
            action.setCheckable(True)
            action.setChecked(language == config.translation.target_lang)
            action.triggered.connect(lambda _checked, lang=language: on_language(lang))
            language_menu.addAction(action)
            self.languages[language] = action
        self.menu.addAction("Open settings and logs folder", on_open_folder)
        self.menu.addSeparator()
        self.menu.addAction("Quit", on_quit)
        self.icon = QSystemTrayIcon(icon)
        self.icon.setContextMenu(self.menu)
        self.set_status("reconnecting")
        self.icon.show()

    def _toggle(self, text: str, slot: Callable[[], None]) -> QAction:
        action = QAction(text, self.menu)
        action.setCheckable(True)
        action.triggered.connect(lambda _checked: slot())
        self.menu.addAction(action)
        return action

    def set_status(self, status: StatusBadge) -> None:
        self.icon.setToolTip(
            f"SubGlass: {status}\nVideo in exclusive fullscreen hides the overlay; "
            "use borderless mode"
        )

    def notify(self, message: str) -> None:
        self.icon.showMessage("SubGlass", message, QSystemTrayIcon.MessageIcon.Warning)
