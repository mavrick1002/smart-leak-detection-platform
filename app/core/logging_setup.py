"""JSON-lines logging with PII redaction (owner: Person B).

Fields passed via `extra={...}` are emitted (Person A logs event=fusion_decision, ingest_rejected,
scenario_replayed, role_failed). Phone numbers and e-mails are redacted from every string field.
Rule: never log citizen report text; log report_id only.
"""
from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone

from app.ingest.pii import redact_text

_STD = set(vars(logging.LogRecord("", 0, "", 0, "", None, None)).keys()) | {"message", "asctime"}


def _clean(v):
    return redact_text(v) if isinstance(v, str) else v


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {"ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"), "level": record.levelname,
               "logger": record.name, "msg": _clean(record.getMessage())}
        out.update({k: _clean(v) for k, v in record.__dict__.items() if k not in _STD})
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out, ensure_ascii=False, default=str)


def setup_logging(level: str = "INFO") -> None:
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [h]
    root.setLevel(level)
