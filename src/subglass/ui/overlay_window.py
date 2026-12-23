"""Translucent always-on-top subtitle window."""

from __future__ import annotations

import html

from PyQt6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QScreen,
    QShowEvent,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
)
from PyQt6.QtWidgets import QApplication, QMenu, QToolTip, QWidget

from subglass.config.schema import OverlayConfig, UiConfig
from subglass.contracts.models import GlossaryMatch, InteractionMode, OverlayRenderPayload, now_ms
from subglass.ui import win32_interop
from subglass.ui.overlay_state import (
    Rect,
    clamp_geometry_to_screens,
    localized,
    status_text,
    term_card,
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
_TOPMOST_INTERVAL_MS = 2000
_CARD_PADDING = 8
CARD_STYLE = f"""QToolTip {{background:#161b28;color:#f4f5fb;border:1px solid #4a5170;
padding:{_CARD_PADDING}px}}"""


def show_card(
    owner: QWidget, term: GlossaryMatch, at: QPoint, above: int, below: int, language: str
) -> None:
    """Qt puts a tooltip under the cursor, where it would hide the subtitles.

    `above` and `below` say how far from `at` the text ends.
    """
    font = QToolTip.font()
    card = QTextDocument()
    card.setDefaultFont(font)
    card.setHtml(text := term_card(term, QFontMetrics(font).height(), language))
    card.adjustSize()
    above += round(card.size().height()) + 2 * _CARD_PADDING
    screen = owner.screen()
    fits = screen is None or at.y() - above >= screen.geometry().top()
    QToolTip.showText(at + QPoint(0, -above if fits else below), text, owner)


class OverlayWindow(QWidget):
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
        self.ui_language = "uk"
        self.setStyleSheet(CARD_STYLE)
        self.tray_menu: QMenu | None = None
        self._opacity = ui.opacity
        self._payload = OverlayRenderPayload([], "reconnecting", self.interaction_mode, 0.0)
        self._document = QTextDocument(self)
        self._document.setDocumentMargin(0)
        self._document.setDefaultFont(QFont("Segoe UI", ui.font_size_pt, QFont.Weight.DemiBold))
        QToolTip.setFont(QFont("Segoe UI", round(ui.font_size_pt * 0.8)))
        self._place(placement)
        self._topmost_timer = QTimer(self)
        self._topmost_timer.timeout.connect(self.keep_on_top)
        self._topmost_timer.start(_TOPMOST_INTERVAL_MS)
        app = QGuiApplication.instance()
        assert isinstance(app, QGuiApplication)
        app.screenRemoved.connect(self._return_to_visible_screen)
        # A mouse move during the animation made Qt drop the definition instead of showing it.
        for effect in (Qt.UIEffect.UI_AnimateTooltip, Qt.UIEffect.UI_FadeTooltip):
            QApplication.setEffectEnabled(effect, False)

    # --- content ---------------------------------------------------------------------------

    def set_appearance(self, ui: UiConfig) -> None:
        self._opacity = ui.opacity
        self._document.setDefaultFont(QFont("Segoe UI", ui.font_size_pt, QFont.Weight.DemiBold))
        QToolTip.setFont(QFont("Segoe UI", round(ui.font_size_pt * 0.8)))
        self.update()

    def show_payload(self, payload: OverlayRenderPayload, notice: str = "") -> None:
        fading = any(u.expires_ms - now_ms() < _FADE_MS for u in payload.utterances[-1:])
        if payload != self._payload or notice != self.notice or fading:
            self._payload, self.notice = payload, notice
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

    def paintEvent(self, a0: QPaintEvent | None) -> None:
        interactive = self.interaction_mode == "interactive"
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        utterances = self._payload.utterances
        text_at = self._layout_text()
        # The panel hugs the text, except while the user moves or resizes the whole window.
        quiet = self._payload.status_badge == "listening" and not interactive
        top = 0.0 if interactive else text_at.y() - (_PADDING if quiet else _BADGE_HEIGHT)
        if not utterances and not self.notice and not interactive:
            painter.end()
            return
        if utterances or self.notice or interactive:
            if utterances and not (interactive or self.notice):
                left = utterances[-1].expires_ms - now_ms()
                painter.setOpacity(max(0.0, min(1.0, left / _FADE_MS)))
            painter.setBrush(QColor(12, 16, 24, round(255 * self._opacity)))
            painter.setPen(QColor("#b8a9ff") if interactive else Qt.PenStyle.NoPen)
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, top + 1, -1, -1), 12, 12)
            painter.save()
            painter.setClipRect(
                QRectF(0, _BADGE_HEIGHT, self.width(), self.height() - _BADGE_HEIGHT)
            )
            overflow = max(
                0.0, self._document.size().height() - self.height() + _BADGE_HEIGHT + _PADDING
            )
            painter.translate(text_at - QPointF(0, overflow))
            self._draw_edge(painter)
            self._document.drawContents(painter)
            painter.restore()
        if interactive:
            painter.setPen(QPen(QColor("#b8a9ff"), 1.5, cap=Qt.PenCapStyle.RoundCap))
            for size in (5, 10):  # the corner that resizes the window
                right, bottom = self.width() - 7, self.height() - 7
                painter.drawLine(QPointF(right - size, bottom), QPointF(right, bottom - size))
        if not quiet:  # subtitles are proof enough that everything works
            painter.translate(0, top)
            self._paint_badge(painter, interactive)
        painter.end()

    def _draw_edge(self, painter: QPainter) -> None:
        """Dark letters around the real ones, for an almost clear panel over a white slide."""
        edge = self._document.clone()
        assert edge is not None
        dark = QTextCharFormat()
        dark.setForeground(QColor(12, 16, 24, 150))
        cursor = QTextCursor(edge)
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.mergeCharFormat(dark)
        for dx, dy in ((-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1)):
            painter.translate(dx, dy)
            edge.drawContents(painter)
            painter.translate(-dx, -dy)

    def _paint_badge(self, painter: QPainter, interactive: bool) -> None:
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
        self.interaction_mode = mode
        win32_interop.apply_overlay_styles(int(self.winId()), mode == "click_through")
        QToolTip.hideText()
        self.update()

    def showEvent(self, a0: QShowEvent | None) -> None:
        super().showEvent(a0)
        self.set_interaction_mode(self.interaction_mode)  # Qt resets the styles on show

    def keep_on_top(self) -> None:
        menu_open = self.tray_menu is not None and self.tray_menu.isVisible()
        covers = menu_open or QToolTip.isVisible() or QApplication.activePopupWidget() is not None
        if self.isVisible() and not covers:
            win32_interop.reassert_topmost(int(self.winId()))

    def term_at(self, position: QPoint) -> GlossaryMatch | None:
        """The locked term under the cursor, in interactive mode only."""
        layout = self._document.documentLayout()
        if self.interaction_mode != "interactive" or layout is None:
            return None
        origin = self._layout_text()
        overflow = max(
            0.0, self._document.size().height() - self.height() + _BADGE_HEIGHT + _PADDING
        )
        term_id = layout.anchorAt(QPointF(position) - origin + QPointF(0, overflow))
        for utterance in self._payload.utterances:
            for term in utterance.locked_terms:
                if term.term_id == term_id:
                    return term
        return None

    def mouseMoveEvent(self, a0: QMouseEvent | None) -> None:
        if a0 is None:
            return
        if term := self.term_at(a0.pos()):
            line = QFontMetrics(self._document.defaultFont()).height()
            y = a0.pos().y()
            above, below = max(line, y - round(self._layout_text().y())), self.height() - y
            show_card(
                self, term, a0.globalPosition().toPoint(), above, max(line, below), self.ui_language
            )
            self.setCursor(Qt.CursorShape.WhatsThisCursor)
            return
        QToolTip.hideText()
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

    def leaveEvent(self, a0: QEvent | None) -> None:
        QToolTip.hideText()

    def _in_resize_corner(self, position: QPoint) -> bool:
        return (
            position.x() > self.width() - _RESIZE_CORNER
            and position.y() > self.height() - _RESIZE_CORNER
        )

    # --- geometry --------------------------------------------------------------------------

    def _place(self, placement: OverlayConfig) -> None:
        screens = QGuiApplication.screens()
        primary = QGuiApplication.primaryScreen() or screens[0]
        screen = next((s for s in screens if s.name() == placement.monitor_name), primary)
        x, y, width, height = _work_area(screen)
        left = round(x + placement.rel_x * width - placement.width / 2)
        top = round(y + placement.rel_y * height - placement.height / 2)
        rect = (left, top, placement.width, placement.height)
        self.setGeometry(*clamp_geometry_to_screens(rect, [_work_area(screen)]))

    def _return_to_visible_screen(self, _removed: QScreen | None = None) -> None:
        primary = QGuiApplication.primaryScreen()
        others = [s for s in QGuiApplication.screens() if s is not primary]
        areas = [_work_area(s) for s in ([primary] if primary else []) + others]
        if areas:
            rect = (self.x(), self.y(), self.width(), self.height())
            self.setGeometry(*clamp_geometry_to_screens(rect, areas))

    def placement(self) -> OverlayConfig:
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
    area = screen.availableGeometry()
    return area.x(), area.y(), area.width(), area.height()
