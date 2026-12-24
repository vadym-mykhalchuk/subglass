"""Validated layout of `config.toml` (schema_version 1)."""

from __future__ import annotations

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from subglass.contracts.models import FRAME_MS, InteractionMode, LockMode

# The languages that `source_lang = "auto"` tells apart.
SPOKEN = ("en", "ru", "uk")


class _Section(BaseModel):
    """Refuses a name it does not know and a value of the wrong kind, also when the code sets it."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class GeneralConfig(_Section):
    mode: Literal["personal", "educational", "saas"] = "personal"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"


class RuntimeConfig(_Section):
    offline_mode: bool = False
    setup_complete: bool = False
    ui_language: Literal["uk", "ru", "en"] = "uk"


class ObservabilityConfig(_Section):
    log_transcripts: bool = False
    metrics_window_size: int = Field(1000, ge=1)


class AudioConfig(_Section):
    device_id: str = "default"
    sample_rate_hz: Literal[16000] = 16000
    watchdog_silence_ms: int = Field(40, ge=20)


class VadConfig(_Section):
    """How speech is cut into phrases. The probabilities are what Silero VAD returns."""

    onset_prob: float = Field(0.50, gt=0, lt=1)
    offset_prob: float = Field(0.35, gt=0, lt=1)
    preroll_ms: int = 320
    hangover_ms: int = 480  # shorter pauses split people who stop to think
    min_speech_ms: int = 352
    soft_pause_ms: int = 128
    soft_max_ms: int = 6016
    hard_max_ms: int = 12000
    hard_cap_rms_window_ms: int = 512
    overlap_ms: int = 192
    partial_speech_gate_ms: int = 608
    partial_cadence_ms: int = Field(500, ge=0)

    @model_validator(mode="after")
    def _check_windows(self) -> Self:
        """The chunker counts frames of 32 ms, so every window has to be a whole number of them."""
        for name in type(self).model_fields:
            value = getattr(self, name)
            is_window = name.endswith("_ms") and name != "partial_cadence_ms"
            if is_window and (value <= 0 or value % FRAME_MS):
                raise ValueError(f"{name} must be a positive multiple of {FRAME_MS}")
        if self.offset_prob > self.onset_prob:
            raise ValueError("offset_prob must not exceed onset_prob")
        # The hard cap must always leave something to emit after the overlap is carried over.
        if self.overlap_ms + self.hard_cap_rms_window_ms >= self.hard_max_ms:
            raise ValueError("hard_max_ms must exceed overlap_ms + hard_cap_rms_window_ms")
        return self


class AsrConfig(_Section):
    """Which model recognises the speech on the processor and which on a graphics card."""

    topic: Literal["general", "software", "backend", "devops", "frontend", "ai"] = "software"
    provider: Literal["faster_whisper"] = "faster_whisper"
    profile: Literal["auto", "gpu", "cpu"] = "auto"
    gpu_model: str = "large-v3-turbo"
    cpu_model_en: str = "small.en"
    cpu_model_multilingual: str = "small"
    compute_type_gpu: str = "int8_float16"
    compute_type_cpu: str = "int8"


class TranslationConfig(_Section):
    """From which language to which, and by what."""

    mt_provider: Literal["ctranslate2", "cloud_deepl", "cloud_openai", "identity"] = "ctranslate2"
    source_lang: str = Field("en", pattern=r"^([a-z]{2}|auto)$")
    target_lang: str = Field("uk", pattern=r"^[a-z]{2}$")
    # Off: Ukrainian and Russian speech keeps its language and only gets the term cards.
    translate_uk_ru: bool = False
    cloud_timeout_ms: int = Field(2500, ge=100, le=2500)


class GlossaryConfig(_Section):
    """The files with terms. A later one overrides the same term of an earlier one."""

    packs: list[str] = ["assets/glossaries/en_it_core.json"]
    lock_mode: LockMode = "exact"
    hot_reload: bool = True


class UiConfig(_Section):
    """How the subtitles look and which hotkeys control them."""

    opacity: float = Field(0.85, ge=0.1, le=1.0)
    font_size_pt: int = Field(15, ge=6, le=72)
    max_visible_utterances: int = Field(3, ge=1, le=3)
    subtitle_ttl_ms: int = Field(7000, ge=500)
    interaction_mode: InteractionMode = "click_through"
    hide_from_screen_share: bool = False
    hotkey_toggle_interactive: str = "Win+Alt+S"
    hotkey_pause: str = "Win+Alt+P"
    hotkey_hide: str = "Win+Alt+H"


class OverlayConfig(_Section):
    """`rel_x`/`rel_y` place the window centre as a fraction of the screen's work area."""

    monitor_name: str = ""
    rel_x: float = Field(0.50, ge=0, le=1)
    rel_y: float = Field(0.85, ge=0, le=1)
    width: int = Field(960, ge=200)
    height: int = Field(180, ge=60)


class SubGlassConfig(_Section):
    """The whole file. Everything has a default, so a short or old file is valid too."""

    schema_version: Literal[1] = 1
    general: GeneralConfig = GeneralConfig()
    runtime: RuntimeConfig = RuntimeConfig()
    observability: ObservabilityConfig = ObservabilityConfig()
    audio: AudioConfig = AudioConfig()
    vad: VadConfig = VadConfig()
    asr: AsrConfig = AsrConfig()
    translation: TranslationConfig = TranslationConfig()
    glossary: GlossaryConfig = GlossaryConfig()
    ui: UiConfig = UiConfig()
    overlay: OverlayConfig = OverlayConfig()
