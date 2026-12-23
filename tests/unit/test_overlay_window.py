import ctypes
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

if sys.platform != "win32":
    pytest.skip("needs Win32", allow_module_level=True)

from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QColor, QIcon, QMouseEvent
from PyQt6.QtWidgets import QApplication, QMenu, QToolTip

from subglass.config.schema import OverlayConfig, SubGlassConfig, UiConfig
from subglass.contracts.models import (
    GlossaryMatch,
    OverlayRenderPayload,
    PipelineHealthEvent,
    RenderedUtterance,
    now_ms,
)
from subglass.glossary.loader import LocalJsonGlossaryRepository
from subglass.ui import win32_interop
from subglass.ui.overlay_window import OverlayWindow
from subglass.ui.panel import SAMPLE_TERM, SAMPLES, Panel
from subglass.ui.tray import SystemTrayController
from subglass.ui.win32_interop import GlobalHotkeyManager, parse_hotkey

pytestmark = pytest.mark.windows_only

PACK = Path(__file__).parents[2] / "assets/glossaries/en_it_core.json"
CLOSURE = GlossaryMatch(
    *("term_closure", "closure", "closure", "x", 0, 7, "GLOSS00", "exact"),
    "Функція з пам'яттю.",
    "замикання",
    "Функция с памятью.",
    "замыкание",
    "A function with memory.",
)


def payload(text: str = "closure захоплює змінні") -> OverlayRenderPayload:
    now = now_ms()
    line = RenderedUtterance("u", 1, "s", text, [CLOSURE], True, now, now + 60_000)
    return OverlayRenderPayload([line], "listening", "interactive", 420.0)


@pytest.fixture
def window(qtbot) -> OverlayWindow:
    window = OverlayWindow(UiConfig(), OverlayConfig())
    qtbot.addWidget(window)
    window.show()
    return window


def ex_style(window: OverlayWindow) -> int:
    return win32_interop.user32.GetWindowLongPtrW(int(window.winId()), win32_interop.GWL_EXSTYLE)


def test_mode_switch_keeps_the_native_window(window: OverlayWindow) -> None:
    hwnd = int(window.winId())
    always = win32_interop.WS_EX_LAYERED | win32_interop.WS_EX_TOOLWINDOW
    pass_through = win32_interop.WS_EX_TRANSPARENT | win32_interop.WS_EX_NOACTIVATE
    assert ex_style(window) & (always | pass_through) == always | pass_through
    window.set_interaction_mode("interactive")
    assert ex_style(window) & (always | pass_through) == always
    window.set_interaction_mode("click_through")
    window.hide()
    window.show()
    assert ex_style(window) & pass_through == pass_through  # Qt must not strip it on show
    assert int(window.winId()) == hwnd


def test_overlay_does_not_take_the_foreground(window: OverlayWindow) -> None:
    assert ctypes.windll.user32.GetForegroundWindow() != int(window.winId())


def test_terms_react_only_in_interactive_mode(window: OverlayWindow) -> None:
    window.show_payload(payload())

    def terms() -> set[str | None]:
        return {
            term and term.term_id
            for x in range(0, window.width(), 8)
            for y in range(0, window.height(), 6)
            for term in [window.term_at(QPoint(x, y))]
        }

    assert terms() == {None}
    window.set_interaction_mode("interactive")
    assert terms() == {None, "term_closure"}


def test_definition_card(window: OverlayWindow, monkeypatch) -> None:
    shown: list[tuple[int, str]] = []
    monkeypatch.setattr(QToolTip, "showText", lambda at, text, _: shown.append((at.y(), text)))

    def point_at(term: GlossaryMatch, y: int = 500, from_bottom: int = 20) -> tuple[int, str]:
        monkeypatch.setattr(window, "term_at", lambda _position: term)
        local, at = QPointF(5, window.height() - from_bottom), QPointF(5, y)
        move, none, keys = QEvent.Type.MouseMove, Qt.MouseButton.NoButton, Qt.KeyboardModifier
        window.mouseMoveEvent(QMouseEvent(move, local, at, none, none, keys.NoModifier))
        return shown[-1]

    short, text = point_at(CLOSURE)
    assert all(part in text for part in ("closure", "замикання", "Функція з пам"))
    window.card_language = "ru"
    assert all(part in point_at(CLOSURE)[1] for part in ("замыкание", "Функция с памятью"))
    window.card_language = "en"
    text = point_at(CLOSURE)[1]
    assert "A function with memory" in text and "замикання" not in text
    own = replace(CLOSURE, definition_en="", definition_ru="")  # a user's pack in one language
    assert "Функція з пам" in point_at(own)[1]
    window.card_language = "uk"
    long, _ = point_at(replace(CLOSURE, definition_short="слово " * 60))
    assert long < short < 500  # a taller card starts higher, so it never covers the sentence
    below, _ = point_at(CLOSURE, y=20)
    assert below > 20  # no room above at the top of the screen
    window.show_payload(payload("closure " * 60))  # a term in the last of several lines
    upper, _ = point_at(CLOSURE, y=440, from_bottom=80)
    lower, _ = point_at(CLOSURE, y=500, from_bottom=20)
    assert upper == lower < short  # the card stays above the whole text
    markup = '<img src="//host/x.png">'
    _, text = point_at(replace(CLOSURE, definition_short=markup, uk_gloss=markup))
    assert "<img" not in text


def test_sample_term_opens_the_card_from_the_glossary(qtbot, monkeypatch) -> None:
    shown: list[str] = []
    monkeypatch.setattr(QToolTip, "showText", lambda _at, text, _owner: shown.append(text))
    entry = LocalJsonGlossaryRepository([PACK]).entries()[SAMPLE_TERM.term_id]
    shared = ("canonical_term", "uk_gloss", "definition_short")
    for name in (*shared, "ru_gloss", "definition_ru", "definition_en"):
        assert getattr(SAMPLE_TERM, name) == getattr(entry, name)
    panel = Panel(SubGlassConfig(), QIcon())
    qtbot.addWidget(panel)
    panel.show()
    caption = panel.preview.caption
    for language in SAMPLES:
        shown.clear()
        panel.choose(language)
        QApplication.processEvents()
        for x in range(0, caption.width(), 8):
            at = QPoint(x, caption.height() // 2)
            qtbot.mouseClick(caption, Qt.MouseButton.LeftButton, pos=at)
        own = {"ru": entry.definition_ru, "en": entry.definition_en}
        assert shown and own.get(language, entry.definition_short) in shown[0]


def test_main_button_keeps_the_focus_while_models_load(qtbot) -> None:
    panel = Panel(SubGlassConfig(), QIcon())
    qtbot.addWidget(panel)
    panel.show()
    panel.primary.setFocus()
    panel.display("loading", "", "", "")
    assert panel.focusWidget() is panel  # not the button that opens the logs folder
    panel.display("ready", "", "", "")
    assert panel.focusWidget() is panel.primary


def test_painting(window: OverlayWindow) -> None:
    def lit_pixels() -> int:
        image = window.grab().toImage()
        ratio = image.devicePixelRatio()
        return sum(
            QColor(image.pixelColor(round(x * ratio), round(y * ratio))).lightness() > 180
            for x in range(40, window.width() - 40, 2)
            for y in range(30, window.height() - 4, 2)
        )

    window.show_payload(OverlayRenderPayload([], "listening", "click_through", 0.0))
    assert lit_pixels() == 0
    window.show_payload(payload())
    assert lit_pixels() > 50
    window.show_payload(OverlayRenderPayload([], "error", "click_through", 0.0), "No model")
    assert lit_pixels() > 20


def test_letters_have_a_dark_edge_without_a_panel(window: OverlayWindow) -> None:
    window._opacity = 0.0
    window.show_payload(payload())
    image = window.grab().toImage()
    pixels = [image.pixelColor(x, y) for x in range(image.width()) for y in range(image.height())]
    assert sum(p.alpha() > 180 and p.lightness() < 40 for p in pixels) > 50


def test_panel_hugs_the_text(window: OverlayWindow) -> None:
    def panel_top() -> int:
        image = window.grab().toImage()
        middle = image.width() // 2
        return next(y for y in range(image.height()) if image.pixelColor(middle, y).alpha())

    window.show_payload(payload())
    one_line = panel_top()
    window.show_payload(payload("слово " * 40))
    assert 0 < panel_top() < one_line
    window.set_interaction_mode("interactive")
    assert panel_top() < 5  # the whole window can be grabbed


def test_only_the_first_instance_starts() -> None:
    assert win32_interop.is_first_instance("SubGlass.test")
    assert not win32_interop.is_first_instance("SubGlass.test")


def test_long_text_keeps_the_newest_line(window: OverlayWindow) -> None:
    now = now_ms()
    lines = [
        RenderedUtterance(str(i), 1, "s", f"line{i} " + "слово " * 60, [], True, now, now + 60_000)
        for i in range(3)
    ]
    window.show_payload(OverlayRenderPayload(lines, "listening", "click_through", 0.0))
    window._layout_text()
    text = window._document.toPlainText()
    assert "line2" in text and "line0" not in text


def test_watchdog_waits_for_menus_and_tooltips(
    window: OverlayWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []
    monkeypatch.setattr(win32_interop, "reassert_topmost", calls.append)
    window.tray_menu = QMenu()
    window.keep_on_top()
    assert len(calls) == 1
    monkeypatch.setattr(window.tray_menu, "isVisible", lambda: True)
    window.keep_on_top()
    monkeypatch.setattr(window.tray_menu, "isVisible", lambda: False)
    monkeypatch.setattr(QApplication, "activePopupWidget", lambda: window.tray_menu)
    window.keep_on_top()
    assert len(calls) == 1
    monkeypatch.setattr(QApplication, "activePopupWidget", lambda: None)
    monkeypatch.setattr(QToolTip, "isVisible", lambda: True)
    window.keep_on_top()
    assert len(calls) == 1  # a definition must not slip behind the subtitles


def test_placement_round_trip(qtbot) -> None:
    window = OverlayWindow(UiConfig(), OverlayConfig(rel_x=0.4, rel_y=0.3, width=600, height=150))
    qtbot.addWidget(window)
    placement = window.placement()
    assert placement.rel_x == pytest.approx(0.4, abs=0.01)
    assert placement.rel_y == pytest.approx(0.3, abs=0.01)
    assert (placement.width, placement.height) == (600, 150)
    window.move(-9000, -9000)
    window._return_to_visible_screen()
    assert window.x() >= -100 and window.y() >= -100


def affinity(window: OverlayWindow) -> int:
    value = ctypes.c_ulong()
    assert ctypes.windll.user32.GetWindowDisplayAffinity(int(window.winId()), ctypes.byref(value))
    return value.value


def test_hiding_from_screen_share_survives_hide_and_show(window: OverlayWindow) -> None:
    assert affinity(window) == win32_interop.WDA_NONE
    assert win32_interop.hide_from_capture(int(window.winId()), True)
    window.hide()
    window.show()
    window.set_interaction_mode("interactive")
    assert affinity(window) == win32_interop.WDA_EXCLUDEFROMCAPTURE
    assert win32_interop.hide_from_capture(int(window.winId()), False)
    assert affinity(window) == win32_interop.WDA_NONE
    assert not win32_interop.hide_from_capture(0, True)


def test_hotkey_parsing() -> None:
    flags, key = parse_hotkey("Win+Alt+S")
    assert flags & 0xF == 0x8 | 0x1 and key == ord("S")
    for bad in ("Win+Alt+Esc", "Hyper+S", "Win+Alt+Ї", ""):
        with pytest.raises(ValueError):
            parse_hotkey(bad)


def test_hotkey_conflict_is_reported(qapp, health: list[PipelineHealthEvent]) -> None:
    first, second = GlobalHotkeyManager(health.append), GlobalHotkeyManager(health.append)
    try:
        assert first.register("Ctrl+Alt+Shift+9", lambda: None)
        assert not ctypes.windll.user32.RegisterHotKey(None, 999, 0x4007, ord("9"))
        assert not second.register("Ctrl+Alt+Shift+9", lambda: None)
        assert not second.register("nonsense", lambda: None)
        assert [e.code for e in health] == ["HOTKEY_CONFLICT"] * 2
    finally:
        first.unregister_all()
    assert second.register("Ctrl+Alt+Shift+9", lambda: None)
    second.unregister_all()


def test_hotkey_reaches_its_action(qapp, qtbot) -> None:
    fired: list[bool] = []
    hotkeys = GlobalHotkeyManager()
    qapp.installNativeEventFilter(hotkeys)
    try:
        assert hotkeys.register("Ctrl+Alt+Shift+9", lambda: fired.append(True))
        thread = ctypes.windll.kernel32.GetCurrentThreadId()
        ctypes.windll.user32.PostThreadMessageW(thread, win32_interop.WM_HOTKEY, 1, 0)
        qtbot.waitUntil(lambda: bool(fired), timeout=2000)
    finally:
        hotkeys.unregister_all()
        qapp.removeNativeEventFilter(hotkeys)


def test_window_can_be_shown_with_the_filter_installed(qapp, qtbot) -> None:
    hotkeys = GlobalHotkeyManager()
    qapp.installNativeEventFilter(hotkeys)
    try:
        window = OverlayWindow(UiConfig(), OverlayConfig())
        qtbot.addWidget(window)
        window.show()
        qtbot.wait(50)
        assert window.isVisible()
    finally:
        qapp.removeNativeEventFilter(hotkeys)


def test_tray_controls_work_without_hotkeys(qtbot) -> None:
    log: list[object] = []

    def note(name: str) -> Callable[[], None]:
        return lambda: log.append(name)

    tray = SystemTrayController(
        QIcon(),
        SubGlassConfig(),
        ["uk", "pl"],
        on_interactive=note("interactive"),
        on_pause=note("pause"),
        on_hide=note("hide"),
        on_bilingual=log.append,
        on_hide_from_share=lambda on: log.append(("share", on)),
        on_language=log.append,
        on_open_folder=note("folder"),
        on_quit=note("quit"),
    )
    try:
        for action in tray.menu.actions():
            if action.menu() is not None:
                action.menu().actions()[1].trigger()
            else:
                action.trigger()
        assert log == [
            "interactive",
            "pause",
            "hide",
            True,
            ("share", True),
            "pl",
            "folder",
            "quit",
        ]
        tray.interactive.setChecked(False)  # reflecting state must not call back
        assert len(log) == 8
    finally:
        tray.icon.hide()
