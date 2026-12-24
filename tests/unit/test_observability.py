import json
import logging
import subprocess
import sys

import keyring
import pytest

from subglass.config.loader import data_dir
from subglass.config.schema import SubGlassConfig
from subglass.config.secrets import get_secret, redact_secret
from subglass.contracts.models import PipelineHealthEvent
from subglass.observability.logging import LOGGER, log_health, setup_logging
from subglass.observability.metrics import MetricsRegistry


def read_log() -> list[dict]:
    text = (data_dir() / "logs" / "subglass.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


@pytest.fixture(autouse=True)
def close_log_file():
    yield
    for handler in LOGGER.handlers[:]:
        LOGGER.removeHandler(handler)
        handler.close()


@pytest.mark.parametrize("log_transcripts", [False, True])
def test_transcripts_are_logged_only_on_request(log_transcripts: bool) -> None:
    config = SubGlassConfig()
    config.observability.log_transcripts = log_transcripts
    setup_logging(config)
    LOGGER.info(
        "final",
        extra={"utterance_id": "u1", "source_text": "a closure", "translated_text": "closure"},
    )
    (record,) = read_log()
    assert record["utterance_id"] == "u1"
    assert ("source_text" in record) is log_transcripts
    assert ("translated_text" in record) is log_transcripts


def test_secrets_never_reach_the_log() -> None:
    setup_logging(SubGlassConfig())
    LOGGER.warning("request failed: api_key=sk-12345 Authorization: Bearer abc.def")
    try:
        raise RuntimeError('{"token": "sk-12345"}')
    except RuntimeError:
        LOGGER.exception("boom")
    log_health(PipelineHealthEvent("translator", "error", "X", "DeepL-Auth-Key sk-12345:fx"))
    raw = json.dumps(read_log())
    assert "sk-12345" not in raw and "abc.def" not in raw
    assert raw.count("[REDACTED]") >= 4
    assert read_log()[2]["component"] == "translator"


def test_redaction_leaves_ordinary_text_alone() -> None:
    assert redact_secret("3 tokens decoded in 20 ms") == "3 tokens decoded in 20 ms"


def test_local_imports_do_not_require_a_credential_backend() -> None:
    # This process has already imported keyring for the cloud tests.
    code = (
        "import sys; sys.modules['keyring'] = None\n"
        "from subglass.observability.logging import redact_secret\n"
        "from subglass.mt.cloud_api import DeepLTranslator, OpenAICompatibleTranslator\n"
        "assert 'secret' not in redact_secret('Bearer secret')"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def test_secret_store_uses_the_subglass_namespace(monkeypatch: pytest.MonkeyPatch) -> None:
    stored = {("SubGlass", "deepl_api_key"): "k"}
    monkeypatch.setattr(keyring, "get_password", lambda *key: stored.get(key))
    assert get_secret("deepl_api_key") == "k"
    assert get_secret("other") is None


def test_metrics_window_is_bounded() -> None:
    metrics = MetricsRegistry(window=100)
    for value in range(1000):
        metrics.record("asr", value)
    metrics.count("VAD_QUEUE_DROP")
    stats = metrics.snapshot()["asr"]
    assert stats["count"] == 100
    assert stats["p50"] == pytest.approx(949.5)
    assert stats["p95"] > stats["p50"]
    assert metrics.counters() == {"VAD_QUEUE_DROP": 1}


def test_log_level_follows_config() -> None:
    config = SubGlassConfig()
    config.general.log_level = "ERROR"
    setup_logging(config)
    LOGGER.warning("hidden")
    assert read_log() == []
    assert LOGGER.level == logging.ERROR
