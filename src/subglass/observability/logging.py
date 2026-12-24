"""Rotating JSONL log without transcript text or secrets."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler

from subglass.config.loader import data_dir
from subglass.config.schema import SubGlassConfig
from subglass.config.secrets import redact_secret
from subglass.contracts.models import PipelineHealthEvent

LOGGER = logging.getLogger("subglass")
_FIELDS = ("component", "event_code", "utterance_id", "metrics")
_TRANSCRIPT_FIELDS = ("source_text", "translated_text")
_LEVELS = {"info": 20, "warning": 30, "error": 40, "critical": 50}


class JsonlFormatter(logging.Formatter):
    """One event per line. What people said gets in only with `log_transcripts`."""

    def __init__(self, log_transcripts: bool) -> None:
        super().__init__()
        self._fields = _FIELDS + (_TRANSCRIPT_FIELDS if log_transcripts else ())

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts_utc": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "message": redact_secret(record.getMessage()),
        }
        for name in self._fields:
            if (value := getattr(record, name, None)) is not None:
                payload[name] = value
        if record.exc_info:
            payload["exception"] = redact_secret(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False, default=str)


def setup_logging(config: SubGlassConfig) -> None:
    """Write to a file and nowhere else. Five full ones of 10 MB are kept."""
    directory = data_dir() / "logs"
    directory.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        directory / "subglass.jsonl", maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    handler.setFormatter(JsonlFormatter(config.observability.log_transcripts))
    for old in LOGGER.handlers[:]:
        LOGGER.removeHandler(old)
        old.close()
    LOGGER.addHandler(handler)
    LOGGER.setLevel(config.general.log_level)
    LOGGER.propagate = False


def log_health(event: PipelineHealthEvent) -> None:
    LOGGER.log(
        _LEVELS[event.severity],
        event.message,
        extra={"component": event.component, "event_code": event.code, "metrics": event.metrics},
    )
