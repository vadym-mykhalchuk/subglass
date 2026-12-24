"""The picture at the top of the panel: a sample caption in front of a painted sunset."""

from __future__ import annotations

import math

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QColor,
    QHideEvent,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QRadialGradient,
)
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

from subglass.config.schema import SubGlassConfig
from subglass.contracts.models import GlossaryMatch, RenderedUtterance
from subglass.ui.card import close_cards, leave_card, show_card
from subglass.ui.overlay_state import card_language, utterance_html

SAMPLES = {
    "uk": "Ми вже очистили cache, але нічого не змінилося.",
    "en": "We already cleared the cache, but nothing changed.",
    "pl": "Wyczyściliśmy już cache, ale nic się nie zmieniło.",
    "ru": "Мы уже очистили cache, но ничего не изменилось.",
}
SAMPLE_TERM = GlossaryMatch(
    *("term_cache", "cache", "cache", "", 0, 5, "", "exact"),
    definition_short="Швидке сховище з копіями даних, до яких часто звертаються, щоб не отримувати "
    "їх щоразу з повільнішого джерела.",
    uk_gloss="кеш",
    definition_ru="Быстрое хранилище с копиями данных, к которым часто обращаются, "
    "чтобы не получать их каждый раз из более медленного источника.",
    ru_gloss="кеш",
    definition_en="Fast storage with copies of data that is needed often, "
    "so that it does not have to come from a slower source every time.",
)


class Preview(QWidget):
    """A painted sunset behind a sample caption with a term that opens a real card."""

    def __init__(self, config: SubGlassConfig) -> None:
        super().__init__()
        self.setMinimumHeight(132)
        self.config = config
        self.target = config.translation.target_lang
        self.caption = QLabel()
        self.caption.setWordWrap(True)
        self.caption.setTextInteractionFlags(
            Qt.TextInteractionFlag.LinksAccessibleByMouse
            | Qt.TextInteractionFlag.LinksAccessibleByKeyboard
        )
        self.caption.linkActivated.connect(self.show_term)
        self.caption.linkHovered.connect(self.show_term)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 0, 14, 14)
        layout.addStretch()
        layout.addWidget(self.caption)
        self.refresh()

    def hideEvent(self, a0: QHideEvent | None) -> None:
        super().hideEvent(a0)
        close_cards(self.caption)

    def refresh(self) -> None:
        """Write the sample again after a change of the language, text size or opacity."""
        close_cards(self.caption)
        ui = self.config.ui
        text = SAMPLES.get(self.target, SAMPLE_TERM.canonical_term)
        self.caption.setText(
            utterance_html(RenderedUtterance("", 1, "", text, [SAMPLE_TERM], True, 0, 0))
        )
        self.caption.setStyleSheet(
            f"QLabel {{font:500 {ui.font_size_pt}pt 'Segoe UI';padding:9px 13px;border-radius:11px;"
            f"background:rgba(12,16,24,{round(ui.opacity * 255)})}}"
        )

    def show_term(self, link: str) -> None:
        """The word was pointed at or clicked. An empty `link` means that the mouse has left it."""
        if link:
            if self.caption.underMouse():
                self.caption.setSelection(0, 0)  # the dotted focus frame is for the keyboard
            elif close_cards(self.caption):  # Enter opens the card, and Enter closes it
                return
            box = self.caption.geometry()
            at = self.mapToGlobal(QPoint(box.x() + 24, box.center().y()))
            language = card_language(self.target, self.config.runtime.ui_language)
            gap = box.height() // 2
            points = self.config.ui.font_size_pt
            show_card(self.caption, SAMPLE_TERM, at, gap, gap, points, language)
        else:
            leave_card(self.caption)

    def paintEvent(self, event: QPaintEvent | None) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(self.rect()), 16, 16)
        painter.setClipPath(clip)
        painter.fillRect(self.rect(), _sky(self.height()))
        self._paint_sun(painter)
        self._paint_stars(painter)
        self._paint_mountains(painter)
        painter.end()

    def _paint_sun(self, painter: QPainter) -> None:
        sun = QPointF(self.width() * 0.72, 42)
        glow = QRadialGradient(sun, 130)
        glow.setColorAt(0, QColor(255, 223, 171, 215))
        glow.setColorAt(1, QColor(255, 173, 139, 0))
        painter.fillRect(self.rect(), glow)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#ffedce"))
        painter.drawEllipse(sun, 24, 24)

    def _paint_stars(self, painter: QPainter) -> None:
        # Multiplying by a prime spreads them, and yet they stand still when the window is redrawn.
        for i in range(38):
            painter.setBrush(QColor(255, 255, 255, 90 + i % 4 * 30))
            at = QPointF(self.width() * ((i * 47) % 101) / 101, 5 + (i * 23) % 51)
            painter.drawEllipse(at, 0.7, 0.7)

    def _paint_mountains(self, painter: QPainter) -> None:
        width, height = self.width(), self.height()
        for ridge, color in enumerate(("#665986", "#494a78", "#30395f", "#192341")):
            path = QPainterPath()
            path.moveTo(0, height)
            for x in range(width + 1):
                path.lineTo(x, _ridge_height(ridge, x, x / width))
            path.lineTo(width, height)
            painter.fillPath(path, QColor(color))


def _sky(height: int) -> QLinearGradient:
    sky = QLinearGradient(0, 0, 0, height)
    for stop, color in ((0, "#354177"), (0.40, "#977fc2"), (0.68, "#f2ad9c"), (1, "#faaf8f")):
        sky.setColorAt(stop, QColor(color))
    return sky


def _ridge_height(ridge: int, x: int, share: float) -> float:
    """Waves of falling size: big ones make the mountains, small ones their rough edge."""
    return (
        56
        + 22 * ridge
        + 18 * math.sin(6 * share + ridge * 2)
        + 10 * math.sin(15 * share + ridge * 8)
        + 5 * math.sin(37 * share + ridge * 3)
        + 1.6 * math.sin(93 * share + 1)
        + 0.75 * math.cos(x * 0.58)
    )
