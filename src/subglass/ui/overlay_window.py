"""Translucent always-on-top subtitle window."""

from __future__ import annotations

import html

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QHideEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QScreen,
    QShowEvent,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
)
from PyQt6.QtWidgets import QApplication, QMenu, QWidget

from subglass.config.schema import OverlayConfig, UiConfig
from subglass.contracts.models import GlossaryMatch, InteractionMode, OverlayRenderPayload, now_ms
from subglass.ui import win32_interop
from subglass.ui.card import Card, leave_card, show_card
from subglass.ui.overlay_state import (
    Rect,
    clamp_geometry_to_screens,
    localized,
    status_text,
    utterance_html,
)

_BADGE_COLORS = {
    "listening": "#3ddc84",
    "paused": "#9aa4b2",
    "degraded": "#ffb020",
    "reconnecting": "#b8a9ff",
    "error": "#ff5a5a",
}
_PADDING = 14
_BADGE_HEIGHT = 22
_RESIZE_CORNER = 24
_FADE_MS = 500
_BLEND_MS = 220  # from the old text to the new one
_TOPMOST_INTERVAL_MS = 2000
_HOVER_MS = 150  # the mouse rests on a term, it does not just pass
_STILL_PX = 3


class OverlayWindow(QWidget):
    """The subtitles, above all other windows.

    Normally the mouse goes through it to the program below. In the `interactive` mode the user can
    drag it and change its size. A change of the text blends in, because a jump would catch the eye.
    """

    def __init__(self, ui: UiConfig, placement: OverlayConfig) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.setMinimumSize(200, 60)
        self.interaction_mode: InteractionMode = ui.interaction_mode
        self.notice = ""
        self.ui_language = self.card_language = "uk"
        self._mouse, self._rested_ms = QPoint(), 0
        self._aim: GlossaryMatch | None = None
        self.tray_menu: QMenu | None = None
        self._opacity = ui.opacity
        self._payload = OverlayRenderPayload([], "reconnecting", self.interaction_mode, 0.0)
        self._before: QPixmap | None = None  # the old text while the new one blends in
        self._after: QPixmap | None = None  # the new text, drawn once for the whole blend
        self._changed_ms = 0
        self._document = QTextDocument(self)
        self._document.setDocumentMargin(0)
        self._document.setDefaultFont(QFont("Segoe UI", ui.font_size_pt, QFont.Weight.Medium))
        self._place(placement)
        self._topmost_timer = QTimer(self)
        self._topmost_timer.timeout.connect(self.keep_on_top)
        self._topmost_timer.start(_TOPMOST_INTERVAL_MS)
        app = QGuiApplication.instance()
        assert isinstance(app, QGuiApplication)
        app.screenRemoved.connect(self._return_to_visible_screen)

    # --- content ---------------------------------------------------------------------------

    def set_appearance(self, ui: UiConfig) -> None:
        self._opacity = ui.opacity
        self._document.setDefaultFont(QFont("Segoe UI", ui.font_size_pt, QFont.Weight.Medium))
        self.update()

    def show_payload(self, payload: OverlayRenderPayload, notice: str = "") -> None:
        """Take what to show. It is called all the time but redraws only what changes."""
        # Two things move by themselves: a line that fades away and new text that blends in.
        fading = any(u.expires_ms - now_ms() < _FADE_MS for u in payload.utterances[-1:])
        if payload != self._payload or notice != self.notice:
            self._before = self.grab() if self.isVisible() else None
            self._changed_ms = now_ms()
            self._payload, self.notice, self._after = payload, notice, None
            self.update()
        elif fading or self._before:
            self.update()

    def _layout_text(self) -> QPointF:
        """Fill the document and return where it is painted."""
        lines = [utterance_html(u) for u in self._payload.utterances]
        if self.notice:
            lines = [f'<p align="center" style="color:#ffd479">{html.escape(self.notice)}</p>']
        available = self.height() - _BADGE_HEIGHT - _PADDING
        self._document.setTextWidth(self.width() - 2 * _PADDING)
        self._document.setHtml("".join(lines))
        while len(lines) > 1 and self._document.size().height() > available:
            lines.pop(0)  # the newest sentence matters most
            self._document.setHtml("".join(lines))
        top = self.height() - _PADDING - self._document.size().height()
        return QPointF(_PADDING, max(_BADGE_HEIGHT, top))

    def _overflow(self) -> float:
        """How much of one very long line does not fit. Its beginning is cut off, not its end."""
        room = self.height() - _BADGE_HEIGHT - _PADDING
        return max(0.0, self._document.size().height() - room)

    def paintEvent(self, a0: QPaintEvent | None) -> None:
        """Draw the text or, right after a change, a mix of the old and the new one."""
        painter = QPainter(self)
        share = (now_ms() - self._changed_ms) / _BLEND_MS
        if self._before is None or share >= 1:
            self._before = self._after = None
            self._paint(painter)
        else:
            if self._after is None:
                self._after = QPixmap(self._before.size())
                self._after.setDevicePixelRatio(self._before.devicePixelRatio())
                self._after.fill(Qt.GlobalColor.transparent)
                layer = QPainter(self._after)
                self._paint(layer)
                layer.end()
            # The two shares add up to the whole, so words that did not change do not blink.
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
            for pixmap, opacity in ((self._before, 1 - share), (self._after, share)):
                painter.setOpacity(opacity)
                painter.drawPixmap(0, 0, pixmap)
        painter.end()

    def _paint(self, painter: QPainter) -> None:
        """The panel, the text on it and, when something is wrong or moves, the badge."""
        interactive = self.interaction_mode == "interactive"
        utterances = self._payload.utterances
        if not (utterances or self.notice or interactive):
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        text_at = self._layout_text()
        # The panel hugs the text, except while the user moves or resizes the whole window.
        quiet = self._payload.status_badge == "listening" and not interactive
        top = 0.0 if interactive else text_at.y() - (_PADDING if quiet else _BADGE_HEIGHT)
        if utterances and not (interactive or self.notice):  # the last line fades away
            left = utterances[-1].expires_ms - now_ms()
            painter.setOpacity(max(0.0, min(1.0, left / _FADE_MS)))
        painter.setBrush(QColor(12, 16, 24, round(255 * self._opacity)))
        painter.setPen(QColor("#b8a9ff") if interactive else Qt.PenStyle.NoPen)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, top + 1, -1, -1), 12, 12)
        self._paint_text(painter, text_at)
        if interactive:
            self._paint_corner(painter)
        if not quiet:  # subtitles are proof enough that everything works
            painter.translate(0, top)
            self._paint_badge(painter, interactive)

    def _paint_text(self, painter: QPainter, text_at: QPointF) -> None:
        """The text with a dark edge. It may not run into the badge above it."""
        painter.save()
        painter.setClipRect(QRectF(0, _BADGE_HEIGHT, self.width(), self.height() - _BADGE_HEIGHT))
        painter.translate(text_at - QPointF(0, self._overflow()))
        self._draw_edge(painter)
        self._document.drawContents(painter)
        painter.restore()

    def _paint_corner(self, painter: QPainter) -> None:
        """Two short lines where the mouse resizes the window."""
        painter.setPen(QPen(QColor("#b8a9ff"), 1.5, cap=Qt.PenCapStyle.RoundCap))
        right, bottom = self.width() - 7, self.height() - 7
        for size in (5, 10):
            painter.drawLine(QPointF(right - size, bottom), QPointF(right, bottom - size))

    def _draw_edge(self, painter: QPainter) -> None:
        """Dark letters around the real ones: the clearer the panel, the darker they are."""
        edge = self._document.clone()
        assert edge is not None
        dark = QTextCharFormat()
        dark.setForeground(QColor(12, 16, 24, round(150 * (1 - self._opacity))))
        cursor = QTextCursor(edge)
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.mergeCharFormat(dark)
        for dx, dy in ((-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1)):
            painter.translate(dx, dy)
            edge.drawContents(painter)
            painter.translate(-dx, -dy)

    def _paint_badge(self, painter: QPainter, interactive: bool) -> None:
        """A coloured dot with one word and, while the window is moved, the delay."""
        painter.setOpacity(1.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(_BADGE_COLORS[self._payload.status_badge]))
        painter.drawEllipse(QRectF(12, 9, 8, 8))
        label = status_text(self._payload.status_badge, self.ui_language)
        if interactive and self._payload.latency_ms:
            unit = localized(self.ui_language, "мс", "ms", "мс")
            label += f"  {self._payload.latency_ms:.0f} {unit}"
        painter.setPen(QColor("#d7dee8"))
        painter.setFont(QFont("Segoe UI", 8))
        painter.drawText(QPointF(26, 17), label)

    # --- interaction -----------------------------------------------------------------------

    def set_interaction_mode(self, mode: InteractionMode) -> None:
        """Let the mouse through or catch it."""
        self.interaction_mode = mode
        win32_interop.apply_overlay_styles(int(self.winId()), mode == "click_through")
        self.update()

    def showEvent(self, a0: QShowEvent | None) -> None:
        super().showEvent(a0)
        self.set_interaction_mode(self.interaction_mode)  # Qt resets the styles on show
        for card in self.findChildren(Card):
            card.setVisible(card.pinned)

    def hideEvent(self, a0: QHideEvent | None) -> None:
        """Cards leave with the subtitles. The pinned ones come back with them."""
        super().hideEvent(a0)
        for card in self.findChildren(Card):
            card.hide() if card.pinned else card.close()

    def keep_on_top(self) -> None:
        """Other programs also claim the top, so claim it again. An open menu stays above."""
        menu_open = self.tray_menu is not None and self.tray_menu.isVisible()
        if self.isVisible() and not menu_open and QApplication.activePopupWidget() is None:
            win32_interop.reassert_topmost(int(self.winId()))

    def term_at(self, position: QPoint) -> GlossaryMatch | None:
        """The term under a point of this window, if there is one."""
        layout = self._document.documentLayout()
        if layout is None or not self.isVisible() or not self.rect().contains(position):
            return None
        origin = self._layout_text() - QPointF(0, self._overflow())
        term_id = layout.anchorAt(QPointF(position) - origin)
        for utterance in self._payload.utterances:
            for term in utterance.locked_terms:
                if term.term_id == term_id:
                    return term
        return None

    def follow_mouse(self, at: QPoint) -> None:
        """Open the card of the term where the mouse rests. Call it all the time.

        Windows tells a click-through window nothing about the mouse. A still mouse opens and
        closes nothing, whatever new subtitles bring under it.
        """
        # The mouse has moved: remember what is under it and start counting.
        if (at - self._mouse).manhattanLength() > _STILL_PX:
            self._mouse, self._rested_ms = at, now_ms() + _HOVER_MS
            covered = isinstance(QApplication.topLevelAt(at), Card)
            self._aim = None if covered else self.term_at(self.mapFromGlobal(at))
            if self._aim is None and not covered:
                leave_card(self)
        elif self._aim and self._rested_ms and now_ms() >= self._rested_ms:
            self._rested_ms = 0
            y = self.mapFromGlobal(at).y()
            above, below = y - round(self._layout_text().y()), self.height() - y
            points = self._document.defaultFont().pointSize()
            show_card(self, self._aim, at, above, below, points, self.card_language)

    def mouseMoveEvent(self, a0: QMouseEvent | None) -> None:
        if a0 is None:
            return
        corner = self._in_resize_corner(a0.pos())
        self.setCursor(Qt.CursorShape.SizeFDiagCursor if corner else Qt.CursorShape.SizeAllCursor)

    def mousePressEvent(self, a0: QMouseEvent | None) -> None:
        handle = self.windowHandle()
        if a0 is None or handle is None or a0.button() != Qt.MouseButton.LeftButton:
            return
        if self._in_resize_corner(a0.pos()):
            handle.startSystemResize(Qt.Edge.RightEdge | Qt.Edge.BottomEdge)
        else:
            handle.startSystemMove()

    def _in_resize_corner(self, position: QPoint) -> bool:
        return (
            position.x() > self.width() - _RESIZE_CORNER
            and position.y() > self.height() - _RESIZE_CORNER
        )

    # --- geometry --------------------------------------------------------------------------

    def _place(self, placement: OverlayConfig) -> None:
        """Return to the saved place, even if that screen is smaller now or gone."""
        screens = QGuiApplication.screens()
        primary = QGuiApplication.primaryScreen() or screens[0]
        screen = next((s for s in screens if s.name() == placement.monitor_name), primary)
        x, y, width, height = _work_area(screen)
        left = round(x + placement.rel_x * width - placement.width / 2)
        top = round(y + placement.rel_y * height - placement.height / 2)
        rect = (left, top, placement.width, placement.height)
        self.setGeometry(*clamp_geometry_to_screens(rect, [_work_area(screen)]))

    def _return_to_visible_screen(self, _removed: QScreen | None = None) -> None:
        """A monitor was unplugged. Move to one that is left."""
        primary = QGuiApplication.primaryScreen()
        others = [s for s in QGuiApplication.screens() if s is not primary]
        areas = [_work_area(s) for s in ([primary] if primary else []) + others]
        if areas:
            rect = (self.x(), self.y(), self.width(), self.height())
            self.setGeometry(*clamp_geometry_to_screens(rect, areas))

    def placement(self) -> OverlayConfig:
        """The place as a share of the screen, so it survives another resolution."""
        screen = self.screen()
        assert screen is not None
        x, y, width, height = _work_area(screen)
        # QRect.center() rounds down, which moved the window one pixel with every save.
        center_x, center_y = self.x() + self.width() / 2, self.y() + self.height() / 2
        return OverlayConfig(
            monitor_name=screen.name(),
            rel_x=min(1.0, max(0.0, round((center_x - x) / width, 4))),
            rel_y=min(1.0, max(0.0, round((center_y - y) / height, 4))),
            width=self.width(),
            height=self.height(),
        )


def _work_area(screen: QScreen) -> Rect:
    """The screen without the taskbar."""
    area = screen.availableGeometry()
    return area.x(), area.y(), area.width(), area.height()
