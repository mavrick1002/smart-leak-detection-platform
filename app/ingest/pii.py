"""PII redaction for logs and the rejection store (no real PII is expected; defence in depth)."""
from __future__ import annotations

import re

_BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_PHONE = re.compile(r"(?:\+?88)?0?1[3-9]\d{8}")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def redact_text(value: str) -> str:
    if not isinstance(value, str):
        return value
    probe = value.translate(_BN_DIGITS)
    if _PHONE.search(probe) or _EMAIL.search(value):
        value = _EMAIL.sub("[email]", value)
        value = _PHONE.sub("[phone]", value.translate(_BN_DIGITS))
    return value


def redact_row(row: dict) -> dict:
    return {k: redact_text(v) if isinstance(v, str) else v for k, v in row.items()}
