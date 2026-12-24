"""Tray icon: full control even when a global hotkey is taken."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from functools import partial

from PyQt6.QtCore import QObject, Qt
from PyQt6.QtGui import QAction, QActionGroup, QIcon
from PyQt6.QtWidgets import QMenu, QSystemTrayIcon

from subglass.config.schema import SubGlassConfig
from subglass.contracts.models import StatusBadge
from subglass.ui.overlay_state import localized, status_text
from subglass.ui.panel import LANGUAGES


class SystemTrayController(QObject):
    """The icon near the clock and its menu. It only calls back, `SubGlassApp` does the work.

    A tick that the app sets with `setChecked` calls nothing. Only a click of the user does.
    """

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
        on_open: Callable[[], None],
    ) -> None:
        super().__init__()
        self._config = config
        self._status: StatusBadge = "reconnecting"
        self.menu = QMenu()
        self.menu.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        # `relabel()` writes the names in the language of the interface.
        self.open_panel = self._action(lambda _on: on_open())
        self.menu.setDefaultAction(self.open_panel)
        self.menu.addSeparator()
        self.interactive = self._toggle(lambda _on: on_interactive())
        self.paused = self._toggle(lambda _on: on_pause())
        self.hidden = self._toggle(lambda _on: on_hide())
        self.menu.addSeparator()
        self.bilingual = self._toggle(on_bilingual, config.glossary.lock_mode == "bilingual_gloss")
        self.hide_from_share = self._toggle(on_hide_from_share, config.ui.hide_from_screen_share)
        self.language_menu = self._language_menu(languages, on_language)
        self.folder = self._action(lambda _on: on_open_folder())
        self.menu.addSeparator()
        self.quit_action = self._action(lambda _on: on_quit())
        self.icon = QSystemTrayIcon(icon)
        self.relabel()
        self.icon.setContextMenu(self.menu)
        click = QSystemTrayIcon.ActivationReason.Trigger
        self.icon.activated.connect(lambda reason: on_open() if reason == click else None)
        self.icon.show()

    def _action(self, slot: Callable[[bool], None]) -> QAction:
        """One line of the menu."""
        action = QAction(self.menu)
        action.triggered.connect(slot)
        self.menu.addAction(action)
        return action

    def _toggle(self, slot: Callable[[bool], None], checked: bool = False) -> QAction:
        """One line with a tick. `slot` learns whether it is ticked now."""
        action = self._action(slot)
        action.setCheckable(True)
        action.setChecked(checked)
        return action

    def _language_menu(self, languages: Sequence[str], on_language: Callable[[str], None]) -> QMenu:
        """The languages of the subtitles, one of them ticked."""
        menu = self.menu.addMenu("")
        assert menu is not None
        group = QActionGroup(menu)  # keeps exactly one of them ticked
        self.languages: dict[str, QAction] = {}
        for language in languages:
            action = QAction(LANGUAGES.get(language, language), group)
            action.setCheckable(True)
            action.setChecked(language == self._config.translation.target_lang)
            action.triggered.connect(lambda _checked, lang=language: on_language(lang))
            menu.addAction(action)
            self.languages[language] = action
        return menu

    def relabel(self) -> None:
        """Write the names again after a change of the interface language or of the hotkeys."""
        t = partial(localized, self._config.runtime.ui_language)
        ui = self._config.ui
        self.open_panel.setText(t("Відкрити SubGlass", "Open SubGlass", "Открыть SubGlass"))
        # Windows shows what follows the tab at the right edge, where hotkeys belong.
        self.interactive.setText(
            t("Перемістити", "Move subtitles", "Переместить") + "\t" + ui.hotkey_toggle_interactive
        )
        self.paused.setText(t("Пауза", "Pause", "Пауза") + "\t" + ui.hotkey_pause)
        self.hidden.setText(t("Сховати", "Hide subtitles", "Скрыть") + "\t" + ui.hotkey_hide)
        self.bilingual.setText(
            t(
                "Переклад термінів у дужках",
                "Translate terms in brackets",
                "Перевод терминов в скобках",
            )
        )
        self.hide_from_share.setText(
            t(
                "Приховати під час показу екрана",
                "Hide from screen sharing",
                "Скрыть при показе экрана",
            )
        )
        self.language_menu.setTitle(t("Мова субтитрів", "Caption language", "Язык субтитров"))
        self.folder.setText(t("Файли й журнали", "Files and logs", "Файлы и журналы"))
        self.quit_action.setText(t("Вийти", "Quit", "Выйти"))
        self.set_status(self._status)

    def set_status(self, status: StatusBadge) -> None:
        self._status = status
        self.icon.setToolTip(f"SubGlass · {status_text(status, self._config.runtime.ui_language)}")

    def notify(self, message: str) -> None:
        """Show a Windows notification."""
        self.icon.showMessage("SubGlass", message, QSystemTrayIcon.MessageIcon.Warning)
