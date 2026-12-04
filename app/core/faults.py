"""Fault-injection switches for the resilience demo (owner: Person B).

Person A's code reads: temporal, hydraulic, reports, impact (role skipped, fused from the rest),
fusion (fallback ranker), db (cached read-only snapshot). set_fault() bumps the data version so the
cached queue is rebuilt.
"""
from __future__ import annotations

import threading

FAULTS: dict[str, bool] = {
    "temporal": False,
    "hydraulic": False,
    "reports": False,
    "impact": False,
    "fusion": False,
    "db": False,
}
_lock = threading.Lock()


def set_fault(name: str, down: bool) -> dict[str, bool]:
    if name not in FAULTS:
        raise KeyError(f"unknown fault '{name}', valid: {sorted(FAULTS)}")
    with _lock:
        FAULTS[name] = bool(down)
        snapshot = dict(FAULTS)
    from app.core import state
    from app.core.metrics import ROLE_FAULT
    ROLE_FAULT.labels(role=name).set(1 if down else 0)
    state.bump("fault")
    return snapshot


def is_down(name: str) -> bool:
    return bool(FAULTS.get(name, False))
