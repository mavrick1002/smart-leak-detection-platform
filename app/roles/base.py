"""Common output type for the four intelligence roles."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class RoleResult:
    score: float | None = None            # 0..1 contribution to suspicion/impact; None = no data
    confidence: float = 0.0               # 0..1 how much this role trusts its own score
    status: str = "ok"                    # ok | degraded | no_data | down
    patterns: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)
    signals: dict = field(default_factory=dict)
    extra: dict = field(default_factory=dict)


def clip01(x: float) -> float:
    return max(0.0, min(1.0, float(x)))
