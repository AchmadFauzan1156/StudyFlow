"""Konfigurasi log bersama untuk API dan worker.

STUDYFLOW_LOG_FORMAT=json menulis satu objek JSON per baris (mudah di-grep dan di-parse dari `docker compose
logs`); "text" untuk development. Field tambahan dikirim lewat `extra={...}` dan ikut tertulis di JSON.
"""

import json
import logging
from datetime import UTC, datetime

# Atribut bawaan LogRecord; sisanya dianggap field tambahan dari `extra`.
_RESERVED = set(vars(logging.makeLogRecord({}))) | {"message", "asctime", "taskName"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key, value in vars(record).items():
            if key not in _RESERVED and not key.startswith("_"):
                entry[key] = value
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


def configure_logging(fmt: str = "text", level: int = logging.INFO) -> None:
    """Memasang handler untuk logger "studyflow" sekali saja (aman dipanggil berulang)."""
    package_logger = logging.getLogger("studyflow")
    if package_logger.handlers:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(
        JsonFormatter() if fmt == "json" else logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    package_logger.addHandler(handler)
    package_logger.setLevel(level)
    package_logger.propagate = False
