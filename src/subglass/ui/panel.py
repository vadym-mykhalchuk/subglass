"""The first-run experience and live controls share the same window."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Literal

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (
    QCloseEvent,
    QColor,
    QHideEvent,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from subglass.config.models_store import PARAKEET, Profile, chosen_model, offers_parakeet
from subglass.config.schema import SPOKEN, SubGlassConfig
from subglass.contracts.models import GlossaryMatch, RenderedUtterance
from subglass.ui.overlay_state import card_language, localized, utterance_html
from subglass.ui.overlay_window import close_cards, leave_card, show_card

LANGUAGES = {"uk": "Українська", "en": "English", "pl": "Polski", "ru": "Русский"}
TOPICS = {
    "software": ("Розробка ПЗ", "Software", "Разработка ПО"),
    "general": ("Загальна", "General", "Общая"),
    "backend": ("Backend", "Backend", "Backend"),
    "devops": ("DevOps", "DevOps", "DevOps"),
    "frontend": ("Frontend", "Frontend", "Frontend"),
    "ai": ("Штучний інтелект", "AI & ML", "Искусственный интеллект"),
}
MODELS = {  # name, then the download in MB
    "base": (("Легке", "Light", "Лёгкое"), 150),
    "small": (("Звичайне", "Standard", "Обычное"), 490),
    PARAKEET: (("Швидке", "Fast", "Быстрое"), 670),
    "large-v3-turbo": (("Потужне", "Powerful", "Мощное"), 1620),
}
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
_PHASE_COLORS = {"ready": "#3ddc84", "degraded": "#ffb020", "retry": "#ff8585", "error": "#ff8585"}
Phase = Literal["setup", "loading", "ready", "paused", "retry", "reconnecting", "degraded", "error"]
STYLE = """
QWidget#root, QScrollArea, QScrollArea > QWidget > QWidget {background:#11141e}
QWidget {font: 14px 'Segoe UI';color:#f4f5fb}
QLabel {background:transparent}
QLabel#brand {font-size:23px;font-weight:700;letter-spacing:-0.5px}
QLabel#headline {font-size:18px;font-weight:600}
QLabel#sub {color:#acb4ca;font-size:13px}
QLabel#legend {font-size:13px;color:#c6cde1;font-weight:600}
QLabel#tag {background:#1c2130;padding:4px 11px;border-radius:12px;font-weight:600;font-size:12px}
QFrame#card {background:#181c29;border-radius:14px}
QPushButton,QComboBox {font-weight:600;border:1px solid #383e52;border-radius:10px;
background:#202535;padding:7px 12px;min-height:21px}
QPushButton:hover,QComboBox:hover {background:#2e3548;border-color:#6a718b}
QPushButton:pressed {background:#363c56}
QPushButton:checked {color:#c9bfff;background:#312e50;border-color:#8880ef}
QPushButton:focus,QComboBox:focus {border-color:#ada3ff}
QPushButton:disabled,QComboBox:disabled {color:#8990a8}
QPushButton#primary {background:#b8a9ff;border:1px solid #b8a9ff;color:#131529;
font-size:16px;padding:11px 22px;border-radius:12px}
QPushButton#primary:hover {background:#d1c6ff}
QPushButton#primary:pressed {background:#a397e5}
QPushButton#primary:disabled {background:#373451;color:#b4acce;border-color:#373451}
QPushButton#primary[running="true"] {background:#26233b;color:#d1c6ff;border-color:#5d549a}
QPushButton#primary[running="true"]:hover {background:#332e52}
QPushButton#link {border:1px solid transparent;background:transparent;
color:#b7bfd7;font-size:13px;padding:3px 5px}
QPushButton#link:hover,QPushButton#link:focus {color:white;background:#272c3f}
QComboBox {padding-right:6px}
QComboBox::drop-down {border:none;width:26px}
QComboBox QAbstractItemView {background:#222638;selection-background-color:#484371;
selection-color:white;border:1px solid #444761;padding:4px;outline:0}
QFrame#divider {background:#292e3f;border:0;max-height:1px}
QSlider::groove:horizontal {background:#34394d;height:5px;border-radius:2px}
QSlider::sub-page:horizontal {background:#ad9bf7;border-radius:2px}
QSlider::handle:horizontal {background:#eeeaff;width:15px;margin:-5px 0;border-radius:7px}
QProgressBar {background:#2a3042;border:0;border-radius:3px;max-height:6px}
QProgressBar::chunk {background:#70e3cd;border-radius:3px}
QScrollBar:vertical {width:10px;background:#171c29}
QScrollBar::handle:vertical {background:#464c64;border-radius:5px;min-height:25px}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0px}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:none}
"""


def brand_icon() -> QIcon:
    pix = QPixmap(128, 128)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    g = QLinearGradient(0, 0, 120, 128)
    g.setColorAt(0, QColor("#bca5ff"))
    g.setColorAt(1, QColor("#6ae8db"))
    p.setBrush(g)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(QRectF(2, 2, 124, 124), 35, 35)
    p.setPen(QPen(QColor("#141932"), 10, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for x, h in enumerate((14, 33, 53, 28, 14)):
        p.drawLine(QPointF(30 + 17 * x, 56 - h / 2), QPointF(30 + 17 * x, 56 + h / 2))
    p.drawLine(QPointF(34, 96), QPointF(71, 96))
    p.drawLine(QPointF(87, 96), QPointF(94, 96))
    p.end()
    return QIcon(pix)


class Selector(QComboBox):
    def paintEvent(self, event: QPaintEvent | None) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#c2badc"), 1.7))
        x = self.width() - 18
        y = self.height() / 2
        painter.drawLine(QPointF(x - 5, y - 2), QPointF(x, y + 3))
        painter.drawLine(QPointF(x, y + 3), QPointF(x + 5, y - 2))
        painter.end()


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
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(self.rect()), 16, 16)
        p.setClipPath(clip)
        sky = QLinearGradient(0, 0, 0, h)
        for stop, color in [(0, "#354177"), (0.40, "#977fc2"), (0.68, "#f2ad9c"), (1, "#faaf8f")]:
            sky.setColorAt(stop, QColor(color))
        p.fillRect(self.rect(), sky)
        sun = QPointF(w * 0.72, 42)
        glow = QRadialGradient(sun, 130)
        glow.setColorAt(0, QColor(255, 223, 171, 215))
        glow.setColorAt(1, QColor(255, 173, 139, 0))
        p.fillRect(self.rect(), glow)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#ffedce"))
        p.drawEllipse(sun, 24, 24)
        for i in range(38):
            p.setBrush(QColor(255, 255, 255, 90 + i % 4 * 30))
            p.drawEllipse(QPointF(w * ((i * 47) % 101) / 101, 5 + (i * 23) % 51), 0.7, 0.7)
        for j, col in enumerate(("#665986", "#494a78", "#30395f", "#192341")):
            path = QPainterPath()
            path.moveTo(0, h)
            for x in range(w + 1):
                u = x / w
                height = (
                    56
                    + 22 * j
                    + 18 * math.sin(6 * u + j * 2)
                    + 10 * math.sin(15 * u + j * 8)
                    + 5 * math.sin(37 * u + j * 3)
                    + 1.6 * math.sin(93 * u + 1)
                    + 0.75 * math.cos(x * 0.58)
                )
                path.lineTo(x, height)
            path.lineTo(w, h)
            p.fillPath(path, QColor(col))
        p.end()


def label(style: str) -> QLabel:
    box = QLabel()
    box.setObjectName(style)
    box.setTextFormat(Qt.TextFormat.PlainText)
    return box


def button(style: str = "") -> QPushButton:
    b = QPushButton()
    b.setObjectName(style)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def _fill(box: QComboBox, items: dict[str, str], current: str) -> None:
    """Without signals. A value that only the settings file has gets a line of its own."""
    box.blockSignals(True)
    box.clear()
    for key, name in (items if current in items else items | {current: current.upper()}).items():
        box.addItem(name, key)
    box.setCurrentIndex(box.findData(current))
    box.blockSignals(False)


class Panel(QWidget):
    primary_clicked = pyqtSignal()
    language_changed = pyqtSignal(str)
    topic_changed = pyqtSignal(str)
    spoken_changed = pyqtSignal(str)
    model_changed = pyqtSignal(str)
    locale_changed = pyqtSignal(str)
    style_changed = pyqtSignal(int, int)
    exit_requested = pyqtSignal()
    minimized = pyqtSignal()

    def __init__(self, config: SubGlassConfig, icon: QIcon, profile: Profile = "cpu") -> None:
        super().__init__()
        self.config = config
        self._profile = profile
        self.phase: Phase = "setup"
        self.active = False
        self.tray_available: Callable[[], bool] = lambda: False
        self.setWindowTitle("SubGlass")
        self.setWindowIcon(icon)
        self.setObjectName("root")
        self.setStyleSheet(STYLE)
        body = QWidget()
        scroll = QScrollArea()
        scroll.setWidget(body)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        layout = QVBoxLayout(body)
        layout.setSpacing(14)
        layout.setContentsMargins(26, 22, 26, 16)
        top = QHBoxLayout()
        top.setSpacing(12)
        logo = QLabel()
        logo.setPixmap(icon.pixmap(38, 38))
        top.addWidget(logo)
        brand = label("brand")
        brand.setText("SubGlass")
        top.addWidget(brand)
        top.addStretch()
        self.tag = label("tag")
        top.addWidget(self.tag, alignment=Qt.AlignmentFlag.AlignVCenter)
        self.locale_box = Selector()
        self.locale_box.setCursor(Qt.CursorShape.PointingHandCursor)
        for key in ("uk", "ru", "en"):
            self.locale_box.addItem(LANGUAGES[key], key)
        self.locale_box.setCurrentIndex(self.locale_box.findData(config.runtime.ui_language))
        self.locale_box.currentIndexChanged.connect(self._locale)
        top.addWidget(self.locale_box)
        layout.addLayout(top)
        self.preview = Preview(config)
        layout.addWidget(self.preview)
        title = QVBoxLayout()
        title.setSpacing(3)
        self.title = label("headline")
        self.info = label("sub")
        self.info.setWordWrap(True)
        self.info.setMinimumHeight(37)
        self.info.setAlignment(Qt.AlignmentFlag.AlignTop)
        title.addWidget(self.title)
        title.addWidget(self.info)
        layout.addLayout(title)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.hide()
        layout.addWidget(self.progress)
        card = QFrame()
        card.setObjectName("card")
        settings = QVBoxLayout(card)
        settings.setSpacing(12)
        settings.setContentsMargins(16, 14, 16, 16)
        layout.addWidget(card)
        fields = QGridLayout()
        fields.setHorizontalSpacing(20)
        fields.setVerticalSpacing(6)
        self.spoken = Selector()
        self.target = Selector()
        self.model = Selector()
        self.topic = Selector()
        self.font_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.font_slider.setRange(10, 32)
        self.opacity.setRange(20, 100)
        self.font_slider.setValue(config.ui.font_size_pt)
        self.opacity.setValue(round(config.ui.opacity * 100))
        self.labels = []
        self._controls = (
            *(self.spoken, self.target, self.model, self.topic),
            *(self.font_slider, self.opacity),
        )
        for i, control in enumerate(self._controls):
            caption = label("legend")
            caption.setBuddy(control)
            self.labels.append(caption)
            fields.addWidget(caption, (i // 2) * 3, i % 2)
            fields.addWidget(control, (i // 2) * 3 + 1, i % 2)
            fields.setColumnStretch(i % 2, 1)
            control.setCursor(Qt.CursorShape.PointingHandCursor)
        fields.setRowMinimumHeight(2, 4)
        fields.setRowMinimumHeight(5, 4)
        self.model.setMinimumWidth(1)  # its long lines must not push the columns apart
        settings.addLayout(fields)
        self.target.currentIndexChanged.connect(self._target)
        for box, signal in (
            (self.topic, self.topic_changed),
            (self.spoken, self.spoken_changed),
            (self.model, self.model_changed),
        ):
            box.currentIndexChanged.connect(lambda _, b=box, s=signal: s.emit(b.currentData()))
        self.font_slider.valueChanged.connect(self._style)
        self.opacity.valueChanged.connect(self._style)
        actions = QGridLayout()
        actions.setHorizontalSpacing(20)
        actions.setVerticalSpacing(8)
        self.move_button = button()
        self.hide_subs = button()
        self.gloss = button()
        self.only_cards = button()
        for i, action in enumerate((self.move_button, self.hide_subs, self.gloss, self.only_cards)):
            action.setCheckable(True)
            actions.addWidget(action, i // 2, i % 2)
        self.gloss.setChecked(config.glossary.lock_mode == "bilingual_gloss")
        settings.addLayout(actions)
        self.primary = button("primary")
        self.primary.clicked.connect(self.primary_clicked)
        self.primary.setDefault(True)
        layout.addWidget(self.primary)
        self.shortcuts = label("sub")
        self.shortcuts.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.shortcuts.setWordWrap(True)
        layout.addWidget(self.shortcuts)
        foot = QHBoxLayout()
        self.folder = button("link")
        self.dismiss = button("link")
        self.dismiss.clicked.connect(self.close)
        self.exit = button("link")
        self.exit.clicked.connect(self.exit_requested)
        foot.addWidget(self.folder)
        foot.addStretch()
        foot.addWidget(self.dismiss)
        foot.addWidget(self.exit)
        layout.addLayout(foot)
        layout.addStretch(1)
        self.relabel()
        self.move_button.setEnabled(False)
        self.hide_subs.setEnabled(False)
        screen = QApplication.primaryScreen()
        self.resize(614, min(760, screen.availableGeometry().height() - 60) if screen else 760)
        self.setMinimumSize(500, 350)

    def tr2(self, uk: str, en: str, ru: str) -> str:
        return localized(self.config.runtime.ui_language, uk, en, ru)

    def _locale(self) -> None:
        self.locale_changed.emit(self.locale_box.currentData())
        self.relabel()

    def relabel(self) -> None:
        t = self.tr2
        self.locale_box.setAccessibleName(
            t("Мова інтерфейсу", "Interface language", "Язык интерфейса")
        )
        self.labels[0].setText(t("Мова відео", "Video language", "Язык видео"))
        self.labels[1].setText(t("Мова субтитрів", "Caption language", "Язык субтитров"))
        self.labels[2].setText(t("Розпізнавання", "Speech recognition", "Распознавание"))
        self.labels[3].setText(t("Тема розмови", "Speech topic", "Тема разговора"))
        self._values()
        for control, caption in zip(self._controls, self.labels, strict=True):
            control.setAccessibleName(caption.text())
        source = self.config.translation.source_lang
        spoken = {
            "en": t("Англійська", "English", "Английский"),
            "auto": t("Автоматично", "Automatic", "Автоматически"),
            "uk": t("Українська", "Ukrainian", "Украинский"),
            "ru": t("Російська", "Russian", "Русский"),
        }
        _fill(self.spoken, spoken, source)
        models = {}
        for name, (names, size) in MODELS.items():
            if name == PARAKEET and not offers_parakeet(self.config, self._profile):
                continue
            models[name] = t(*names) + t(f" · {size} МБ", f" · {size} MB", f" · {size} МБ")
            if name.startswith("large") and self._profile == "cpu":
                models[name] += t(" · для NVIDIA", " · for NVIDIA", " · для NVIDIA")
        chosen = chosen_model(self.config, self._profile)
        _fill(self.model, models, chosen)
        self.only_cards.setChecked(not self.config.translation.translate_uk_ru)
        self.only_cards.setText(
            t(
                "Без перекладу (укр., рос.)",
                "No translation (UKR, RUS)",
                "Без перевода (рус., укр.)",
            )
        )
        self.only_cards.setToolTip(
            t(
                "Українське й російське мовлення лишається своєю мовою. "
                "Терміни мають картки мовою субтитрів.",
                "Ukrainian and Russian speech stays in its own language. "
                "Terms get cards in the caption language.",
                "Русская и украинская речь остаётся на своём языке. "
                "У терминов есть карточки на языке субтитров.",
            )
        )
        self.only_cards.setEnabled(source in ("auto", "uk", "ru"))
        current = self.target.currentData() or self.config.translation.target_lang
        original = t(" · оригінал", " · original", " · оригинал")
        targets = {k: name + original * (k == source) for k, name in LANGUAGES.items()}
        _fill(self.target, targets, current)
        _fill(self.topic, {k: t(*names) for k, names in TOPICS.items()}, self.config.asr.topic)
        self.topic.setEnabled(source in ("auto", *SPOKEN) and chosen != PARAKEET)  # takes no hints
        self.gloss.setText(t("Переклад термінів", "Term translations", "Перевод терминов"))
        self.gloss.setToolTip(
            t(
                "Додає переклад у дужках: closure (замикання). Для українських і російських.",
                "Adds a translation in brackets: closure (замикання). Ukrainian and Russian only.",
                "Добавляет перевод в скобках: closure (замыкание). Для русского и украинского.",
            )
        )
        self.move_button.setToolTip(self.config.ui.hotkey_toggle_interactive)
        self.hide_subs.setToolTip(self.config.ui.hotkey_hide)
        keys = self.config.ui
        self.primary.setToolTip(keys.hotkey_pause)
        self.shortcuts.setText(
            "   ·   ".join(
                (
                    t("Перемістити", "Move", "Переместить")
                    + "  "
                    + (keys.hotkey_toggle_interactive or "—"),
                    t("Пауза", "Pause", "Пауза") + "  " + (keys.hotkey_pause or "—"),
                    t("Сховати", "Hide", "Скрыть") + "  " + (keys.hotkey_hide or "—"),
                )
            )
        )
        self.folder.setText(t("Файли й журнали", "Files and logs", "Файлы и журналы"))
        self.dismiss.setText(t("Згорнути в трей", "Send to tray", "Свернуть в трей"))
        self.exit.setText(t("Вийти", "Quit", "Выйти"))
        self.reflect(self.move_button.isChecked(), self.hide_subs.isChecked())

    def _target(self) -> None:
        chosen = self.target.currentData()
        if chosen:
            self.preview.target = chosen
            self.preview.refresh()
            self.language_changed.emit(chosen)

    def choose(self, language: str) -> None:
        self.target.blockSignals(True)
        self.target.setCurrentIndex(self.target.findData(language))
        self.target.blockSignals(False)
        self.preview.target = language
        self.preview.refresh()

    def _values(self) -> None:
        self.labels[4].setText(
            self.tr2("Розмір тексту", "Text size", "Размер текста")
            + f"   {self.font_slider.value()} pt"
        )
        self.labels[5].setText(
            self.tr2("Непрозорість фону", "Background opacity", "Непрозрачность фона")
            + f"   {self.opacity.value()}%"
        )

    def _style(self) -> None:
        self._values()
        self.style_changed.emit(self.font_slider.value(), self.opacity.value())
        self.preview.refresh()

    def reflect(self, moving: bool, hidden: bool) -> None:
        self.move_button.setChecked(moving)
        self.hide_subs.setChecked(hidden)
        self.move_button.setText(
            self.tr2("Зафіксувати", "Lock position", "Закрепить")
            if moving
            else self.tr2("Перемістити", "Move", "Переместить")
        )
        self.hide_subs.setText(
            self.tr2("Показати", "Show", "Показать")
            if hidden
            else self.tr2("Сховати", "Hide", "Скрыть")
        )

    def display(
        self, phase: Phase, title: str, info: str, action: str, progress: int | None = None
    ) -> None:
        self.phase = phase
        self.title.setText(title)
        self.info.setText(info)
        self.primary.setText(action)
        # A disabled button passes the focus on, and Enter would then open the logs folder.
        if phase == "loading" and self.focusWidget() is self.primary:
            self.setFocus()
        self.primary.setEnabled(phase != "loading")
        if phase != "loading" and self.focusWidget() is self:
            self.primary.setFocus()
        # Bright only when it starts something, quiet when it would stop the captions.
        self.primary.setProperty("running", phase in ("ready", "degraded", "reconnecting"))
        self.primary.setStyleSheet("")  # Qt does not restyle after a property change
        spoken = self.config.translation.source_lang
        self.only_cards.setEnabled(phase != "loading" and spoken in ("auto", "uk", "ru"))
        for box in (self.target, self.spoken, self.model):
            box.setEnabled(phase != "loading")
        self.move_button.setEnabled(True)
        self.hide_subs.setEnabled(True)
        self.dismiss.setVisible(self.active and self.tray_available())
        self.gloss.setEnabled(self.target.currentData() in ("uk", "ru"))
        self.progress.setVisible(progress is not None)
        if progress is not None:
            self.progress.setValue(progress)
        self.tag.setStyleSheet(f"color:{_PHASE_COLORS.get(phase, '#b8a9ff')}")
        self.tag.setText(
            "●  "
            + {
                "setup": self.tr2("Перший запуск", "Welcome", "Первый запуск"),
                "loading": self.tr2("Підготовка", "Preparing", "Подготовка"),
                "ready": self.tr2("Активно", "Live", "Активно"),
                "paused": self.tr2("Пауза", "Paused", "Пауза"),
                "retry": self.tr2("Помилка", "Error", "Ошибка"),
                "degraded": self.tr2("Локально", "Local", "Локально"),
                "reconnecting": self.tr2("Підключення", "Connecting", "Подключение"),
                "error": self.tr2("Звук", "Audio", "Звук"),
            }[phase]
        )

    def reveal(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event: QCloseEvent | None) -> None:
        if self.active and self.tray_available():
            self.hide()
            self.minimized.emit()
        else:
            self.exit_requested.emit()
        if event:
            event.accept()
