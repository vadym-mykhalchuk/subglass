import ctypes
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

if sys.platform != "win32":
    pytest.skip("needs Win32", allow_module_level=True)

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QColor, QIcon, QImage
from PyQt6.QtWidgets import QApplication, QMenu, QWidget

from subglass.config.schema import OverlayConfig, SubGlassConfig, UiConfig
from subglass.contracts.models import (
    GlossaryMatch,
    OverlayRenderPayload,
    PipelineHealthEvent,
    RenderedUtterance,
    now_ms,
)
from subglass.glossary.loader import LocalJsonGlossaryRepository
from subglass.ui import overlay_window, win32_interop
from subglass.ui.card import LEAVE_MS, Card, close_cards
from subglass.ui.overlay_window import OverlayWindow
from subglass.ui.panel import Panel
from subglass.ui.panel_text import PanelText
from subglass.ui.preview import SAMPLE_TERM, SAMPLES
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


def cards(owner: QWidget) -> list[Card]:
    return [card for card in owner.findChildren(Card) if card.isVisible()]


@pytest.fixture
def point(window: OverlayWindow, monkeypatch) -> Callable[..., list[Card]]:
    """Rest the mouse on a term, `up` pixels above the lower edge of the window."""
    clock = [now_ms()]
    monkeypatch.setattr(overlay_window, "now_ms", lambda: clock[0])

    def point(term: GlossaryMatch | None = CLOSURE, up: int = 20) -> list[Card]:
        monkeypatch.setattr(window, "term_at", lambda _position: term)
        window.follow_mouse(QPoint(-9000, -9000))
        at = window.mapToGlobal(QPoint(60, window.height() - up))
        window.follow_mouse(at)
        window.follow_mouse(at)
        assert term is None or not cards(window) or cards(window)[0].pinned  # not in passing
        clock[0] += 200
        window.follow_mouse(at)
        return cards(window)

    return point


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


def test_pinning_the_window_starts_subglass_again(window: OverlayWindow) -> None:
    hwnd = int(window.winId())
    win32_interop.set_taskbar_identity(hwnd, "pythonw.exe -m subglass", "subglass.ico,0")
    store, saved = ctypes.c_void_p(), win32_interop._TextVariant()
    win32_interop.shell32.SHGetPropertyStoreForWindow(
        hwnd, win32_interop._IID_PROPERTY_STORE, ctypes.byref(store)
    )
    relaunch_command = win32_interop._PropertyKey(win32_interop._APP_USER_MODEL, 2)
    win32_interop._get_property(store, ctypes.byref(relaunch_command), ctypes.byref(saved))
    assert saved.text == "pythonw.exe -m subglass"


def test_overlay_does_not_take_the_foreground(window: OverlayWindow) -> None:
    assert ctypes.windll.user32.GetForegroundWindow() != int(window.winId())


def test_terms_are_found_in_both_modes(window: OverlayWindow) -> None:
    window.show_payload(payload())

    def terms() -> set[str | None]:
        return {
            term and term.term_id
            for x in range(0, window.width(), 8)
            for y in range(0, window.height(), 6)
            for term in [window.term_at(QPoint(x, y))]
        }

    assert terms() == {None, "term_closure"}
    window.set_interaction_mode("interactive")
    assert terms() == {None, "term_closure"}
    window.hide()
    assert terms() == {None}


def test_definition_card(window: OverlayWindow, point) -> None:
    def open_card(term: GlossaryMatch = CLOSURE, up: int = 20) -> Card:
        close_cards(window)
        (card,) = point(term, up)
        return card

    window.move(40, 400)
    window.show_payload(payload())
    text_top = window.mapToGlobal(window._layout_text().toPoint()).y()
    short = open_card()
    assert all(part in short.text() for part in ("closure", "замикання", "Функція з пам"))
    assert short.geometry().bottom() < text_top
    window.card_language = "ru"
    text = open_card().text()
    assert "замыкание" in text and "Функция с памятью" in text
    window.card_language = "en"
    text = open_card().text()
    assert "A function with memory" in text and "замикання" not in text
    own = replace(CLOSURE, definition_en="", definition_ru="")  # a user's pack in one language
    assert "Функція з пам" in open_card(own).text()
    window.card_language = "uk"
    long = open_card(replace(CLOSURE, definition_short="слово " * 60))
    assert long.height() > short.height() and long.geometry().bottom() < text_top
    window.move(40, -100)
    assert open_card().y() > window.geometry().bottom()  # no room above at the top of the screen
    window.move(40, 400)
    window.show_payload(payload("closure " * 60))  # a term in the last of several lines
    upper, lower = open_card(up=80).y(), open_card(up=20).y()
    assert upper == lower < text_top  # the card stays above the whole text
    markup = '<img src="//host/x.png">'
    assert (
        "<img" not in open_card(replace(CLOSURE, definition_short=markup, uk_gloss=markup)).text()
    )


def test_card_closes_after_the_mouse_unless_it_is_pinned(window, point, qtbot) -> None:
    left = Qt.MouseButton.LeftButton
    window.show_payload(payload())
    point()
    point(None)
    assert cards(window)  # there is time to reach the card
    qtbot.waitUntil(lambda: not cards(window), timeout=3000)

    (card,) = point()
    qtbot.mouseClick(card, left)
    window.show_payload(payload("інше речення"))  # the subtitles went on
    point(None)
    qtbot.wait(LEAVE_MS + 100)
    assert cards(window) == [card] == point()  # and the term does not open a second one
    assert len(point(replace(CLOSURE, term_id="other"))) == 2

    before = card.pos()
    qtbot.mousePress(card, left, pos=QPoint(10, 10))
    qtbot.mouseMove(card, QPoint(70, 50))
    qtbot.mouseRelease(card, left)
    assert card.isVisible() and card.pos() == before + QPoint(60, 40)

    window.hide()
    assert not cards(window)
    window.show()
    assert cards(window) == [card]  # only the pinned one comes back
    qtbot.mouseClick(card, left)
    assert not cards(window)


def test_card_stays_above_the_subtitles(window: OverlayWindow, point) -> None:
    window.set_interaction_mode("interactive")
    window.show_payload(payload())
    (card,) = point()
    card.move(window.pos() + QPoint(20, 20))
    window.keep_on_top()
    assert QApplication.topLevelAt(card.geometry().center()) is card


def test_card_is_hidden_from_screen_share_with_the_subtitles(window: OverlayWindow, point) -> None:
    assert affinity(point()[0]) == win32_interop.WDA_NONE
    close_cards(window)
    assert win32_interop.hide_from_capture(int(window.winId()), True)
    assert affinity(point()[0]) == win32_interop.WDA_EXCLUDEFROMCAPTURE


def test_sample_term_opens_the_card_from_the_glossary(qtbot, monkeypatch) -> None:
    entry = LocalJsonGlossaryRepository([PACK]).entries()[SAMPLE_TERM.term_id]
    shared = ("canonical_term", "uk_gloss", "definition_short")
    for name in (*shared, "ru_gloss", "definition_ru", "definition_en"):
        assert getattr(SAMPLE_TERM, name) == getattr(entry, name)
    panel = Panel(SubGlassConfig(), QIcon())
    qtbot.addWidget(panel)
    panel.show()
    caption = panel.preview.caption
    monkeypatch.setattr(caption, "underMouse", lambda: True)
    for language in SAMPLES:
        panel.choose(language)
        assert not cards(caption)  # the old card was in the old language
        QApplication.processEvents()
        for x in range(0, caption.width(), 8):
            at = QPoint(x, caption.height() // 2)
            qtbot.mouseClick(caption, Qt.MouseButton.LeftButton, pos=at)
        own = {"ru": entry.definition_ru, "en": entry.definition_en}
        (card,) = cards(caption)
        assert own.get(language, entry.definition_short) in card.text()
    monkeypatch.setattr(caption, "underMouse", lambda: False)  # Enter on the keyboard
    for visible in (0, 1, 0, 1):
        panel.preview.show_term(SAMPLE_TERM.term_id)
        assert len(cards(caption)) == visible
    panel.hide()
    assert not cards(caption)


def test_main_button_keeps_the_focus_while_models_load(qtbot) -> None:
    panel = Panel(SubGlassConfig(), QIcon())
    qtbot.addWidget(panel)
    panel.show()
    panel.primary.setFocus()
    panel.display(PanelText("loading", "", "", ""))
    assert panel.focusWidget() is panel  # not the button that opens the logs folder
    panel.display(PanelText("ready", "", "", ""))
    assert panel.focusWidget() is panel.primary


def picture(window: OverlayWindow) -> QImage:
    window._changed_ms = 0  # the new text has replaced the old one
    return window.grab().toImage()


def test_new_words_blend_in_and_old_ones_do_not_blink(window: OverlayWindow, monkeypatch) -> None:
    clock = [now_ms()]
    monkeypatch.setattr(overlay_window, "now_ms", lambda: clock[0])
    line = replace(payload().utterances[0], expires_ms=clock[0] + 60_000)
    frames = []
    for text, wait in (("слово", 1000), ("слово слово", 110), ("слово слово", 110)):
        shown = OverlayRenderPayload([replace(line, translated_text=text)], "listening", "x", 0.0)
        window.show_payload(shown)
        clock[0] += wait
        frames.append(window.grab().toImage())
    lit = [
        (x, y)
        for x in range(frames[2].width())
        for y in range(frames[2].height())
        if frames[2].pixelColor(x, y).lightness() > 200
    ]
    old = [p for p in lit if frames[0].pixelColor(*p).lightness() > 200]
    new = [p for p in lit if frames[0].pixelColor(*p).lightness() < 60]
    assert old and new and window._before is None
    assert all(abs(frames[1].pixelColor(*p).lightness() - 255) < 60 for p in old)
    assert all(80 < frames[1].pixelColor(*p).lightness() < 190 for p in new)


def test_text_is_drawn_once_for_a_blend(window: OverlayWindow, monkeypatch) -> None:
    clock = [now_ms()]
    monkeypatch.setattr(overlay_window, "now_ms", lambda: clock[0])
    window.show_payload(payload("слово"))
    picture(window)
    drawn = []
    paint = window._paint
    monkeypatch.setattr(window, "_paint", lambda painter: (drawn.append(1), paint(painter)))
    window.show_payload(payload("слово слово"))
    for _ in range(5):
        clock[0] += 30
        window.grab()
    assert len(drawn) <= 2  # the picture of the old text and that of the new one


def test_painting(window: OverlayWindow) -> None:
    def lit_pixels() -> int:
        image = picture(window)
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
    image = picture(window)
    pixels = [image.pixelColor(x, y) for x in range(image.width()) for y in range(image.height())]
    assert sum(p.alpha() > 180 and p.lightness() < 40 for p in pixels) > 50


def test_panel_hugs_the_text(window: OverlayWindow) -> None:
    def panel_top() -> int:
        image = picture(window)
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


def test_watchdog_waits_for_menus(window: OverlayWindow, monkeypatch: pytest.MonkeyPatch) -> None:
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


def affinity(window: QWidget) -> int:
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
        on_open=note("open"),
    )
    try:
        for action in tray.menu.actions():
            if action.menu() is not None:
                action.menu().actions()[1].trigger()
            else:
                action.trigger()
        assert log == [
            "open",
            "interactive",
            "pause",
            "hide",
            True,
            ("share", True),
            "pl",
            "folder",
            "quit",
        ]
        for toggle in (tray.interactive, tray.bilingual, tray.hide_from_share):
            toggle.setChecked(False)  # reflecting state must not call back
        assert len(log) == 9
    finally:
        tray.icon.hide()
