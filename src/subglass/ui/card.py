"""The card with the definition of a term, the same over the subtitles and in the panel."""

from __future__ import annotations

from PyQt6.QtCore import QEvent, QPoint, Qt, QTimer
from PyQt6.QtGui import QEnterEvent, QGuiApplication, QMouseEvent
from PyQt6.QtWidgets import QApplication, QLabel, QWidget

from subglass.contracts.models import GlossaryMatch
from subglass.ui import win32_interop
from subglass.ui.overlay_state import term_card

LEAVE_MS = 600  # enough to move from the term to its card
_GAP = 6
_WIDTH = 23  # in line heights


class Card(QLabel):
    """The definition of a term. A click pins it to the screen, the next click closes it."""

    def __init__(self, owner: QWidget, term: GlossaryMatch, points: int, language: str) -> None:
        super().__init__(
            owner,  # Windows keeps an owned window above its owner
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.term_id = term.term_id
        self.pinned = self._closes = self._dragged = False
        self._grab = QPoint()
        self._leaving = QTimer(self)
        self._leaving.setSingleShot(True)
        self._leaving.setInterval(LEAVE_MS)
        self._leaving.timeout.connect(self.close)
        self._points = round(points * 0.8)
        self._style("#4a5170")
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setWordWrap(True)
        self.setText(term_card(term, language))
        self.ensurePolished()  # the height depends on the font of the style sheet
        # As wide as a comfortable line of text, as high as this definition needs.
        width = _WIDTH * self.fontMetrics().height()
        self.setFixedSize(width, self.heightForWidth(width))
        # A card must not show up on a shared screen when the subtitles do not.
        window = owner.window()
        assert window is not None
        hidden = win32_interop.is_hidden_from_capture(int(window.winId()))
        win32_interop.hide_from_capture(int(self.winId()), hidden)

    def _style(self, border: str) -> None:
        self.setStyleSheet(
            f"QLabel {{background:#161b28;color:#f4f5fb;border:1px solid {border};padding:8px;"
            f"border-radius:0;font:400 {self._points}pt 'Segoe UI'}}"
        )

    def leave(self) -> None:
        """The mouse has gone. Close soon, unless it comes back or the card is pinned."""
        if not self.pinned and not self._leaving.isActive():
            self._leaving.start()

    def stay(self) -> None:
        self._leaving.stop()

    def enterEvent(self, event: QEnterEvent | None) -> None:
        self.stay()

    def leaveEvent(self, a0: QEvent | None) -> None:
        self.leave()

    def mousePressEvent(self, ev: QMouseEvent | None) -> None:
        """Pin the card. A click on a pinned one closes it, but only when the button goes up."""
        if ev is None or ev.button() != Qt.MouseButton.LeftButton:
            return
        self._grab = ev.globalPosition().toPoint() - self.pos()
        self._closes, self._dragged = self.pinned, False
        self.pinned = True
        self.stay()
        self._style("#b8a9ff")

    def mouseMoveEvent(self, ev: QMouseEvent | None) -> None:
        """Drag the card. A hand that shakes a little during a click does not move it."""
        if ev is None or not ev.buttons() & Qt.MouseButton.LeftButton:
            return
        to = ev.globalPosition().toPoint() - self._grab
        far = (to - self.pos()).manhattanLength() >= QApplication.startDragDistance()
        if self._dragged or far:
            self._dragged = True
            self.move(to)

    def mouseReleaseEvent(self, ev: QMouseEvent | None) -> None:
        if ev and ev.button() == Qt.MouseButton.LeftButton and self._closes and not self._dragged:
            self.close()


def show_card(
    owner: QWidget,
    term: GlossaryMatch,
    at: QPoint,
    above: int,
    below: int,
    points: int,
    language: str,
) -> None:
    """`above` and `below` say how far from `at` the text ends: the card must not cover it."""
    for card in owner.findChildren(Card):
        if card.term_id == term.term_id and card.isVisible():
            card.stay()
            return
        if not card.pinned:
            card.close()
    card = Card(owner, term, points, language)
    # Above the text if there is room, otherwise below it, and always on the screen.
    screen = QGuiApplication.screenAt(at) or owner.screen()
    assert screen is not None
    area = screen.geometry()
    x = max(area.left(), min(at.x() - 4 * _GAP, area.right() - card.width()))
    y = at.y() - above - _GAP - card.height()
    card.move(x, y if y >= area.top() else at.y() + below + _GAP)
    card.show()


def leave_card(owner: QWidget) -> None:
    """The mouse has left the term. The card waits a moment for it."""
    for card in owner.findChildren(Card):
        card.leave()


def close_cards(owner: QWidget) -> bool:
    """True when there was a card to close."""
    cards = [card for card in owner.findChildren(Card) if card.isVisible()]
    for card in cards:
        card.close()
    return bool(cards)
