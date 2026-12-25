"""Packaging smoke checks. No actual playback device or model downloads required."""

from __future__ import annotations

from importlib import import_module


def check(models: bool) -> int:
    """Draw both windows and read the glossary. With `models` also translate a sentence."""
    import ctranslate2
    import onnxruntime
    import pyaudiowpatch
    from PyQt6.QtWidgets import QApplication

    from subglass.config.schema import SubGlassConfig
    from subglass.glossary.loader import LocalJsonGlossaryRepository
    from subglass.pipeline.factory import PipelineFactory, glossary_paths
    from subglass.ui.overlay_window import OverlayWindow
    from subglass.ui.panel import Panel, brand_icon
    from subglass.ui.panel_text import PanelText

    # SubGlass imports these only when it needs them, so a bundle without them would fail later.
    for name in ("subglass.config.download", "subglass.mt.cloud_api"):
        import_module(name)
    app = QApplication(["SubGlass"])
    config = SubGlassConfig()
    config.runtime.offline_mode = True
    config.asr.profile = "cpu"
    entries = LocalJsonGlossaryRepository(glossary_paths(config)).entries()
    panel = Panel(config, brand_icon())
    panel.display(PanelText("setup", "SubGlass", "English → Українська", "Start"))
    overlay = OverlayWindow(config.ui, config.overlay)
    app.processEvents()
    if panel.grab().isNull() or overlay.grab().isNull() or not entries:
        raise RuntimeError("The desktop could not be rendered")
    print(
        "Desktop OK",
        len(entries),
        "terms",
        ctranslate2.__version__,
        onnxruntime.__version__,
        pyaudiowpatch.get_portaudio_version(),
    )
    if models:
        factory = PipelineFactory(config, lambda e: None, lambda text: None)
        pipeline = factory.pipeline()
        pipeline._asr.warmup()
        text = pipeline.translator.provider.translate("The server is ready.", "en", "uk")
        if not text or text.isascii():
            raise RuntimeError("No Ukrainian translation")
        print("CPU models OK")
    return 0
