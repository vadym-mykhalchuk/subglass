import numpy as np
import psutil
import pytest

from subglass.asr.faster_whisper import FasterWhisperProvider
from subglass.config.models_store import ModelMissingError, ModelsStore, whisper_model_id
from subglass.contracts.models import SpeechSegment


@pytest.mark.slow_model
def test_phrases_of_new_lengths_do_not_add_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    """oneDNN used to keep prepared code for every length: 40 phrases took 170 MB."""
    monkeypatch.delenv("SUBGLASS_CONFIG_DIR")
    try:
        path = ModelsStore(offline=True).ensure(whisper_model_id("small.en"))
    except ModelMissingError:
        pytest.skip("faster-whisper-small.en is not downloaded")
    asr = FasterWhisperProvider(lambda: path)
    noise = np.random.default_rng(0).normal(0, 0.05, 16_000 * 20).astype(np.float32)

    def hear(seconds: float) -> None:
        audio = noise[: int(seconds * 16_000)]
        asr.transcribe(SpeechSegment("s", "u", 1, 0, 1000, audio, True, "interim_cadence"))

    hear(20)
    before = psutil.Process().memory_info().rss
    for number in range(40):
        hear(6 + number * 0.33)
    assert psutil.Process().memory_info().rss - before < 60e6
