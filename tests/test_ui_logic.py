"""Unit tests for the UI display rules (ui/logic.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ui"))

from logic import display_confidence, factor_text, is_quiet, is_stale, needs_review  # noqa: E402


def item(**kw):
    base = {"confidence": 0.69, "confidence_band": "medium", "review_required": False, "fallback": False,
            "pattern": ["night_flow_uplift"], "role_status": {"temporal": "ok", "hydraulic": "ok"},
            "caveats": [], "conflicts": [], "data_freshness": {"pressure_feed_status": "live", "rank_frozen_at": None}}
    base.update(kw)
    return base


def test_rulebook_s3_never_high_confidence_on_stale_input():
    stale_high = item(confidence=0.9, confidence_band="high",
                      data_freshness={"pressure_feed_status": "stale", "rank_frozen_at": "2025-12-01T14:32:00Z"})
    value, band, capped = display_confidence(stale_high)
    assert capped and value == "≤ 0.50" and "CAPPED" in band and "HIGH" not in band
    assert needs_review(stale_high)


def test_live_high_confidence_is_shown_as_is():
    assert display_confidence(item(confidence=0.8, confidence_band="high")) == ("0.80", "🟢 HIGH", False)


def test_stale_signals():
    assert is_stale(item(data_freshness={"pressure_feed_status": "offline"}))
    assert is_stale(item(pattern=["stale_data"]))
    assert is_stale(item(role_status={"hydraulic": "degraded"}))
    assert not is_stale(item(role_status={"hydraulic": "no_data"}))  # no sensor is not stale


def test_fallback_always_needs_review():
    assert needs_review(item(fallback=True))


def test_quiet_items_and_null_factor():
    assert is_quiet(item(pattern=["normal"]))
    assert not is_quiet(item(pattern=["normal"], review_required=True))
    assert not is_quiet(item(pattern=["normal"], conflicts=["x"]))
    assert factor_text(None) == "n/a" and factor_text(0.781) == "0.78"
