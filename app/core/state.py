"""In-process data version counter used to invalidate the queue cache.

OWNER: Person A. Call bump() after any write that can change ranking.
"""
from __future__ import annotations

import threading

_version = 0
_lock = threading.Lock()


def bump(reason: str = "") -> int:
    global _version
    with _lock:
        _version += 1
        return _version


def version() -> int:
    return _version
