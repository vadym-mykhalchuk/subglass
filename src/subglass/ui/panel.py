"""The first-run experience and live controls share the same window."""

from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (
    QCloseEvent,
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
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
from subglass.ui.overlay_state import localized
from subglass.ui.panel_text import PanelText, Phase
from subglass.ui.preview import Preview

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
_PHASE_COLORS = {"ready": "#3ddc84", "degraded": "#ffb020", "retry": "#ff8585"}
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
    """The logo: a sound wave above a line of text."""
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
    """A drop-down list. The style sheet takes away Qt's arrow, so this one draws its own."""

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


def label(style: str) -> QLabel:
    """`style` is a name from `STYLE`, such as "headline"."""
    box = QLabel()
    box.setObjectName(style)
    box.setTextFormat(Qt.TextFormat.PlainText)
    return box


def button(style: str = "") -> QPushButton:
    """`style` is a name from `STYLE`, such as "primary"."""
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
    """The main window: what SubGlass does now, and under it all settings.

    It decides nothing. Its signals tell `SubGlassApp` what the user wants, and the app answers with
    `display()`, `choose()`, `reflect()` or `relabel()`.
    """

    primary_clicked = pyqtSignal()
    language_changed = pyqtSignal(str)
    topic_changed = pyqtSignal(str)
    spoken_changed = pyqtSignal(str)
    model_changed = pyqtSignal(str)
    locale_changed = pyqtSignal(str)
    style_changed = pyqtSignal(int, int)
    exit_requested = pyqtSignal()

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
        self.preview = Preview(config)
        # From top to bottom, as it is on the screen.
        layout = self._scrolled_layout()
        layout.addLayout(self._header(icon))
        layout.addWidget(self.preview)
        layout.addLayout(self._state_lines())
        layout.addWidget(self.progress)
        layout.addWidget(self._settings())
        layout.addWidget(self._main_button())
        layout.addWidget(self.shortcuts)
        layout.addLayout(self._footer())
        layout.addStretch(1)
        self.relabel()
        self.move_button.setEnabled(False)
        self.hide_subs.setEnabled(False)
        screen = QApplication.primaryScreen()
        self.resize(614, min(760, screen.availableGeometry().height() - 60) if screen else 760)
        self.setMinimumSize(500, 350)

    # --- parts of the window ---------------------------------------------------------------

    def _scrolled_layout(self) -> QVBoxLayout:
        """On a low screen the content scrolls instead of being squeezed."""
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
        return layout

    def _header(self, icon: QIcon) -> QHBoxLayout:
        """The logo, the state in one word and the language of the interface."""
        row = QHBoxLayout()
        row.setSpacing(12)
        logo = QLabel()
        logo.setPixmap(icon.pixmap(38, 38))
        row.addWidget(logo)
        brand = label("brand")
        brand.setText("SubGlass")
        row.addWidget(brand)
        row.addStretch()
        self.tag = label("tag")
        row.addWidget(self.tag, alignment=Qt.AlignmentFlag.AlignVCenter)
        self.locale_box = Selector()
        self.locale_box.setCursor(Qt.CursorShape.PointingHandCursor)
        for key in ("uk", "ru", "en"):
            self.locale_box.addItem(LANGUAGES[key], key)
        self.locale_box.setCurrentIndex(self.locale_box.findData(self.config.runtime.ui_language))
        self.locale_box.currentIndexChanged.connect(self._locale)
        row.addWidget(self.locale_box)
        return row

    def _state_lines(self) -> QVBoxLayout:
        """What happens now and what to do about it, with a bar while something downloads."""
        lines = QVBoxLayout()
        lines.setSpacing(3)
        self.title = label("headline")
        self.info = label("sub")
        self.info.setWordWrap(True)
        self.info.setMinimumHeight(37)  # two lines, so that nothing below jumps
        self.info.setAlignment(Qt.AlignmentFlag.AlignTop)
        lines.addWidget(self.title)
        lines.addWidget(self.info)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.hide()
        return lines

    def _settings(self) -> QFrame:
        """The frame with the lists, the sliders and the switches."""
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setSpacing(12)
        layout.setContentsMargins(16, 14, 16, 16)
        layout.addLayout(self._fields())
        layout.addLayout(self._switches())
        return card

    def _fields(self) -> QGridLayout:
        """Four lists and two sliders in two columns, each under its caption."""
        self.spoken, self.target = Selector(), Selector()
        self.model, self.topic = Selector(), Selector()
        self.font_slider = QSlider(Qt.Orientation.Horizontal)
        self.font_slider.setRange(10, 32)
        self.font_slider.setValue(self.config.ui.font_size_pt)
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(20, 100)
        self.opacity.setValue(round(self.config.ui.opacity * 100))
        self._controls = (
            *(self.spoken, self.target, self.model, self.topic),
            *(self.font_slider, self.opacity),
        )
        grid = QGridLayout()
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(6)
        self.labels = [label("legend") for _ in self._controls]
        for i, (caption, control) in enumerate(zip(self.labels, self._controls, strict=True)):
            row, column = divmod(i, 2)
            caption.setBuddy(control)
            grid.addWidget(caption, row * 3, column)
            grid.addWidget(control, row * 3 + 1, column)
            grid.setColumnStretch(column, 1)
            control.setCursor(Qt.CursorShape.PointingHandCursor)
        for gap in (2, 5):  # every third row is empty and keeps the pairs apart
            grid.setRowMinimumHeight(gap, 4)
        self.model.setMinimumWidth(1)  # its long lines must not push the columns apart
        self.target.currentIndexChanged.connect(self._target)
        # Every list only reports the key of the chosen line.
        for box, signal in (
            (self.topic, self.topic_changed),
            (self.spoken, self.spoken_changed),
            (self.model, self.model_changed),
        ):
            box.currentIndexChanged.connect(lambda _, b=box, s=signal: s.emit(b.currentData()))
        self.font_slider.valueChanged.connect(self._style)
        self.opacity.valueChanged.connect(self._style)
        return grid

    def _switches(self) -> QGridLayout:
        """Four buttons that stay pressed. `SubGlassApp` decides what they do."""
        self.move_button, self.hide_subs = button(), button()
        self.gloss, self.only_cards = button(), button()
        grid = QGridLayout()
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(8)
        for i, switch in enumerate((self.move_button, self.hide_subs, self.gloss, self.only_cards)):
            switch.setCheckable(True)
            grid.addWidget(switch, i // 2, i % 2)
        self.gloss.setChecked(self.config.glossary.lock_mode == "bilingual_gloss")
        return grid

    def _main_button(self) -> QPushButton:
        """Start, pause or try again, and the hotkeys under it."""
        self.primary = button("primary")
        self.primary.clicked.connect(self.primary_clicked)
        self.primary.setDefault(True)
        self.shortcuts = label("sub")
        self.shortcuts.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.shortcuts.setWordWrap(True)
        return self.primary

    def _footer(self) -> QHBoxLayout:
        """Links to the log folder, into the tray and out of SubGlass."""
        row = QHBoxLayout()
        self.folder, self.dismiss, self.exit = button("link"), button("link"), button("link")
        self.dismiss.clicked.connect(self.close)
        self.exit.clicked.connect(self.exit_requested)
        row.addWidget(self.folder)
        row.addStretch()
        row.addWidget(self.dismiss)
        row.addWidget(self.exit)
        return row

    # --- words -----------------------------------------------------------------------------

    def tr2(self, uk: str, en: str, ru: str) -> str:
        """The text in the language of the interface."""
        return localized(self.config.runtime.ui_language, uk, en, ru)

    def _locale(self) -> None:
        self.locale_changed.emit(self.locale_box.currentData())
        self.relabel()

    def relabel(self) -> None:
        """Write everything again after a change of the interface language or of the settings."""
        self._name_fields()
        self._fill_lists()
        self._name_buttons()
        self.reflect(self.move_button.isChecked(), self.hide_subs.isChecked())

    def _name_fields(self) -> None:
        """The captions above the lists and sliders."""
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
            control.setAccessibleName(caption.text())  # screen readers say this

    def _fill_lists(self) -> None:
        """The four lists. What does not work with the chosen language is missing or grey."""
        t = self.tr2
        source = self.config.translation.source_lang
        spoken = {
            "en": t("Англійська", "English", "Английский"),
            "auto": t("Автоматично", "Automatic", "Автоматически"),
            "uk": t("Українська", "Ukrainian", "Украинский"),
            "ru": t("Російська", "Russian", "Русский"),
        }
        _fill(self.spoken, spoken, source)
        chosen = chosen_model(self.config, self._profile)
        _fill(self.model, self._models_on_offer(), chosen)
        original = t(" · оригінал", " · original", " · оригинал")
        targets = {k: name + original * (k == source) for k, name in LANGUAGES.items()}
        _fill(
            self.target, targets, self.target.currentData() or self.config.translation.target_lang
        )
        _fill(self.topic, {k: t(*names) for k, names in TOPICS.items()}, self.config.asr.topic)
        self.topic.setEnabled(source in ("auto", *SPOKEN) and chosen != PARAKEET)  # takes no hints

    def _models_on_offer(self) -> dict[str, str]:
        """The models for the chosen language, each with the size of its download."""
        t = self.tr2
        models = {}
        for name, (names, size) in MODELS.items():
            if name == PARAKEET and not offers_parakeet(self.config, self._profile):
                continue
            models[name] = t(*names) + t(f" · {size} МБ", f" · {size} MB", f" · {size} МБ")
            if name.startswith("large") and self._profile == "cpu":
                models[name] += t(" · для NVIDIA", " · for NVIDIA", " · для NVIDIA")
        return models

    def _name_buttons(self) -> None:
        """The words on the buttons, their tooltips and the line with the hotkeys."""
        t, keys = self.tr2, self.config.ui
        self.only_cards.setChecked(not self.config.translation.translate_uk_ru)
        self.only_cards.setEnabled(self.config.translation.source_lang in ("auto", "uk", "ru"))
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
        self.gloss.setText(t("Переклад термінів", "Term translations", "Перевод терминов"))
        self.gloss.setToolTip(
            t(
                "Додає переклад у дужках: closure (замикання). Для українських і російських.",
                "Adds a translation in brackets: closure (замикання). Ukrainian and Russian only.",
                "Добавляет перевод в скобках: closure (замыкание). Для русского и украинского.",
            )
        )
        self.move_button.setToolTip(keys.hotkey_toggle_interactive)
        self.hide_subs.setToolTip(keys.hotkey_hide)
        self.primary.setToolTip(keys.hotkey_pause)
        hotkeys = (
            (t("Перемістити", "Move", "Переместить"), keys.hotkey_toggle_interactive),
            (t("Пауза", "Pause", "Пауза"), keys.hotkey_pause),
            (t("Сховати", "Hide", "Скрыть"), keys.hotkey_hide),
        )
        self.shortcuts.setText("   ·   ".join(f"{name}  {key or '—'}" for name, key in hotkeys))
        self.folder.setText(t("Файли й журнали", "Files and logs", "Файлы и журналы"))
        self.dismiss.setText(t("Згорнути в трей", "Send to tray", "Свернуть в трей"))
        self.exit.setText(t("Вийти", "Quit", "Выйти"))

    # --- what the user changes, and what SubGlassApp shows ----------------------------------

    def _target(self) -> None:
        """The user has picked another language of the subtitles."""
        chosen = self.target.currentData()
        if chosen:
            self.preview.target = chosen
            self.preview.refresh()
            self.language_changed.emit(chosen)

    def choose(self, language: str) -> None:
        """Show this language of the subtitles without a signal that it has changed."""
        self.target.blockSignals(True)
        self.target.setCurrentIndex(self.target.findData(language))
        self.target.blockSignals(False)
        self.preview.target = language
        self.preview.refresh()

    def _values(self) -> None:
        """The numbers above the two sliders."""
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
        """Show whether the subtitles are movable and hidden. Hotkeys and the tray change it too."""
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

    def display(self, text: PanelText) -> None:
        """Show another state. `describe()` has chosen the words, here they reach the widgets."""
        self.phase = text.phase
        loading = text.phase == "loading"
        self.title.setText(text.title)
        self.info.setText(text.info)
        self.primary.setText(text.action)
        # A disabled button passes the focus on, and Enter would then open the logs folder.
        if loading and self.focusWidget() is self.primary:
            self.setFocus()
        self.primary.setEnabled(not loading)
        if not loading and self.focusWidget() is self:
            self.primary.setFocus()
        # Bright only when it starts something, quiet when it would stop the captions.
        self.primary.setProperty("running", text.phase in ("ready", "degraded", "reconnecting"))
        self.primary.setStyleSheet("")  # Qt does not restyle after a property change
        self._allow_changes(loading)
        self.dismiss.setVisible(self.active and self.tray_available())
        self.progress.setVisible(text.progress is not None)
        if text.progress is not None:
            self.progress.setValue(text.progress)
        self._show_tag()

    def _allow_changes(self, loading: bool) -> None:
        """While models load, nothing may ask for other ones."""
        spoken = self.config.translation.source_lang
        self.only_cards.setEnabled(not loading and spoken in ("auto", "uk", "ru"))
        for box in (self.target, self.spoken, self.model):
            box.setEnabled(not loading)
        self.move_button.setEnabled(True)
        self.hide_subs.setEnabled(True)
        self.gloss.setEnabled(self.target.currentData() in ("uk", "ru"))

    def _show_tag(self) -> None:
        """The state in one word, at the top."""
        t = self.tr2
        names: dict[Phase, str] = {
            "setup": t("Перший запуск", "Welcome", "Первый запуск"),
            "loading": t("Підготовка", "Preparing", "Подготовка"),
            "ready": t("Активно", "Live", "Активно"),
            "paused": t("Пауза", "Paused", "Пауза"),
            "retry": t("Помилка", "Error", "Ошибка"),
            "degraded": t("Локально", "Local", "Локально"),
            "reconnecting": t("Підключення", "Connecting", "Подключение"),
        }
        self.tag.setStyleSheet(f"color:{_PHASE_COLORS.get(self.phase, '#b8a9ff')}")
        self.tag.setText(f"●  {names[self.phase]}")

    def reveal(self) -> None:
        """Bring the panel to the front, also from the tray or the taskbar."""
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event: QCloseEvent | None) -> None:
        """While captions run, the cross only puts the panel into the tray. Otherwise it quits."""
        if self.active and self.tray_available():
            self.hide()
        else:
            self.exit_requested.emit()
        if event:
            event.accept()
