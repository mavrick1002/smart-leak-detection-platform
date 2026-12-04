"""Pure display rules for the operator UI (no Streamlit), unit-tested in tests/test_ui_logic.py."""
from __future__ import annotations

STALE_WORDS = ("stale", "offline", "delayed", "frozen")
STALE_CAP = 0.5  # highest confidence the UI will display for a DMA with stale/degraded input

ROLE_LABEL = {
    "temporal": "Temporal / NRW anomaly",
    "hydraulic": "Hydraulic / stress",
    "reports": "Citizen reports (NLP)",
    "impact": "Impact ranker",
}
BAND = {"high": "🟢 HIGH", "medium": "🟡 MEDIUM", "low": "🔴 LOW"}


def is_stale(item: dict) -> bool:
    """True when this DMA's assessment rests on stale, offline or frozen input (rulebook §9 C, §16)."""
    fr = item.get("data_freshness") or {}
    if fr.get("pressure_feed_status") in ("stale", "offline") or fr.get("rank_frozen_at"):
        return True
    if "stale_data" in (item.get("pattern") or []):
        return True
    if any(s == "degraded" for s in (item.get("role_status") or {}).values()):
        return True
    return any(w in c.lower() for c in item.get("caveats") or [] for w in STALE_WORDS)


def display_confidence(item: dict) -> tuple[str, str, bool]:
    """(value, band label, capped). Rulebook §3: never show high confidence on stale or missing data."""
    conf = item.get("confidence")
    band = item.get("confidence_band")
    if conf is None:
        return "—", "unknown", False
    if is_stale(item) and (band == "high" or conf > STALE_CAP):
        return f"≤ {STALE_CAP:.2f}", f"🟡 CAPPED (stale input; model said {conf:.2f})", True
    return f"{conf:.2f}", BAND.get(band, "unknown"), False


def needs_review(item: dict) -> bool:
    return bool(item.get("review_required", True)) or bool(item.get("fallback")) or display_confidence(item)[2]


def is_quiet(item: dict) -> bool:
    """Nothing unusual and nothing for a human to do: shown in the compact table, not as a card."""
    return (item.get("pattern") or []) == ["normal"] and not needs_review(item) and not item.get("conflicts")


def factor_text(value) -> str:
    return "n/a" if value is None else f"{float(value):.2f}"
