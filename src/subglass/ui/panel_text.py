"""What the panel says in every state of SubGlass. Without Qt, so it is easy to read and test."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Literal

from subglass.config.models_store import ModelMissingError
from subglass.contracts.models import StatusBadge
from subglass.ui.overlay_state import localized

Phase = Literal["setup", "loading", "ready", "paused", "retry", "reconnecting", "degraded"]
Translate = Callable[[str, str, str], str]  # Ukrainian, English, Russian -> the panel's language
_DISK_FULL = 28


@dataclass(frozen=True)
class PanelState:
    """Everything the words depend on. While it stays equal, the panel need not be drawn again."""

    ui_language: str
    source_lang: str
    target_lang: str
    status: StatusBadge
    begun: bool  # the user has pressed "Start captions"
    running: bool  # there is a pipeline
    pending: bool  # the models or the language are being changed
    error: Exception | None  # why the start failed
    notice: str  # the last line from the model loader
    estimate_mb: int  # what the first start has to download
    offline: bool
    cloud: bool  # finished phrases leave the computer
    hidden: bool
    interactive: bool
    hotkey_pause: str
    hotkey_hide: str


@dataclass(frozen=True)
class PanelText:
    """The words for one state. The panel takes its colours from `phase`."""

    phase: Phase
    title: str
    info: str
    action: str  # on the main button
    progress: int | None = None  # percent of a download


def describe(state: PanelState) -> PanelText:
    """The first that fits wins: a failure, the first start, loading, live captions."""
    t = partial(localized, state.ui_language)
    if state.error:
        return _failure(state, state.error, t)
    if not state.begun:
        return _welcome(state, t)
    if not state.running or state.pending:
        return _loading(state, t)
    return _live(state, t)


def _failure(state: PanelState, error: Exception, t: Translate) -> PanelText:
    """What went wrong, said as something that the user can do about it."""
    cause = error.__cause__
    if isinstance(error, MemoryError):
        info = t(
            "Закрийте зайві програми, щоб звільнити пам’ять.",
            "Close some programs to free up memory.",
            "Закройте лишние программы, чтобы освободить память.",
        )
    elif not isinstance(error, ModelMissingError):
        info = t(
            "Відкрийте журнал у папці logs, щоб побачити деталі.",
            "See the logs folder for details.",
            "Откройте журнал в папке logs, чтобы увидеть подробности.",
        )
    elif isinstance(cause, OSError) and cause.errno == _DISK_FULL:
        info = t(
            "Звільніть місце на диску й повторіть завантаження.",
            "Free up disk space and retry.",
            "Освободите место на диске и повторите загрузку.",
        )
    elif state.offline:
        info = t(
            "Моделей немає. Вимкніть автономний режим і перезапустіть SubGlass.",
            "Models missing. Turn off offline mode in config.toml and restart.",
            "Моделей нет. Отключите автономный режим и перезапустите SubGlass.",
        )
    else:
        info = t(
            "Перевірте з’єднання й місце на диску. Завантаження можна продовжити.",
            "Check your connection and free disk space. You can resume the download.",
            "Проверьте соединение и место на диске. Загрузку можно продолжить.",
        )
    title = t(
        "Не вдалося запустити субтитри",
        "Could not start captions",
        "Не удалось запустить субтитры",
    )
    return PanelText("retry", title, info, t("Спробувати знову", "Try again", "Попробовать снова"))


def _welcome(state: PanelState, t: Translate) -> PanelText:
    """Before the first start: what to expect and how much there is to download."""
    source = {
        "en": t("англійською", "English", "на английском"),
        "uk": t("українською", "Ukrainian", "на украинском"),
        "ru": t("російською", "Russian", "на русском"),
        "auto": t(
            "англійською, українською чи російською",
            "English, Ukrainian or Russian",
            "на английском, украинском или русском",
        ),
    }.get(state.source_lang, state.source_lang.upper())
    info = t(
        f"Увімкніть відео {source}. Мікрофон не потрібен.",
        f"Play a video in {source}. No microphone needed.",
        f"Включите видео {source}. Микрофон не нужен.",
    )
    if state.estimate_mb and not state.offline:
        info += t(
            f" Одноразове завантаження моделей — близько {state.estimate_mb} МБ.",
            f" One-time model download of about {state.estimate_mb} MB.",
            f" Одноразовая загрузка моделей — около {state.estimate_mb} МБ.",
        )
    else:
        info += t(
            " Використовуємо моделі на цьому комп’ютері.",
            " Using models on this computer.",
            " Используем модели на этом компьютере.",
        )
    title = t(
        "Субтитри для звуку з комп’ютера",
        "Captions for your computer audio",
        "Субтитры для звука с компьютера",
    )
    return PanelText(
        "setup", title, info, t("Увімкнути субтитри", "Start captions", "Включить субтитры")
    )


def _loading(state: PanelState, t: Translate) -> PanelText:
    """While models are downloaded, checked and loaded."""
    action = t("Підготовка…", "Preparing…", "Подготовка…")
    # The loader reports "Downloading <model>/<file>: <n>%".
    download = re.search(r"Downloading (.+?)/(.+): (\d+)%", state.notice)
    if download is None:
        title = t("Готуємо субтитри", "Getting captions ready", "Готовим субтитры")
        info = t(
            "Перевіряємо файли та запускаємо моделі на вашому комп’ютері.",
            "Checking files and starting models on your computer.",
            "Проверяем файлы и запускаем модели на вашем компьютере.",
        )
        return PanelText("loading", title, info, action)
    model, file, percent = download.groups()
    if model.startswith(("faster-whisper", "parakeet")):
        task = t("Розпізнавання", "Speech recognition", "Распознавание")
    elif "silero" in model:
        task = t("Виявлення мовлення", "Voice detection", "Обнаружение речи")
    else:
        task = t("Переклад", "Translation", "Перевод")
    title = t("Завантажуємо моделі", "Downloading models", "Загружаем модели")
    return PanelText("loading", title, f"{task} · {file} · {percent}%", action, int(percent))


def _live(state: PanelState, t: Translate) -> PanelText:
    """Captions are on. A pause or trouble with the sound comes before the usual advice."""
    title = t("Субтитри ввімкнено", "Captions are on", "Субтитры включены")
    pause = t("Призупинити", "Pause captions", "Приостановить")
    in_the_tray = t("меню в треї", "the tray menu", "меню в трее")  # when no hotkey is free
    if state.status == "paused":
        info = t(
            "Щоб продовжити, натисніть кнопку або ",
            "To resume, use the button or ",
            "Чтобы продолжить, нажмите кнопку или ",
        )
        return PanelText(
            "paused",
            t("Субтитри на паузі", "Captions paused", "Субтитры на паузе"),
            info + (state.hotkey_pause or in_the_tray),
            t("Продовжити", "Resume captions", "Продолжить"),
        )
    if state.status in ("error", "reconnecting"):
        info = t(
            "Перевірте пристрій відтворення Windows. Повторимо підключення автоматично.",
            "Check the Windows output device. SubGlass reconnects automatically.",
            "Проверьте устройство вывода Windows. Подключение повторится автоматически.",
        )
        title = t("Підключаємо звук", "Connecting to audio", "Подключаем звук")
        return PanelText("reconnecting", title, info, pause)
    if state.status == "degraded":
        info = t(
            "Працюємо на локальній резервній моделі.",
            "Using a local fallback model.",
            "Работаем на локальной резервной модели.",
        )
        return PanelText("degraded", title, info, pause)
    if state.hidden:
        title = t("Субтитри приховано", "Captions hidden", "Субтитры скрыты")
        info = t("Натисніть «Показати» або ", "Choose Show or press ", "Нажмите «Показать» или ")
        info += state.hotkey_hide or in_the_tray
    elif state.interactive:
        info = t(
            "Перетягніть субтитри, куди зручно. Щоб змінити розмір, тягніть правий нижній кут.",
            "Drag the captions where you want them. Drag the lower right corner to resize them.",
            "Перетащите субтитры, куда удобно. Чтобы изменить размер, тяните правый нижний угол.",
        )
    elif state.cloud:
        info = t(
            "Завершені фрази надсилаються хмарному перекладачу.",
            "Final sentences are sent to your cloud translation service.",
            "Готовые фразы отправляются облачному переводчику.",
        )
    else:
        info = t(
            "Відтворіть відео чи дзвінок. Наведіть мишу на блакитне слово, щоб відкрити картку. "
            "Натисніть на картку, щоб закріпити її.",
            "Play a video or call. Point at a blue word to open its card. "
            "Click the card to pin it.",
            "Включите видео или звонок. Наведите мышь на голубое слово, чтобы открыть карточку. "
            "Нажмите на карточку, чтобы закрепить её.",
        )
    return PanelText("ready", title, info, pause)
