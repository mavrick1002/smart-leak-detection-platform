"""Checks added with fusion-v1.1 (Research & Implementation Blueprint review):
cross-script incidents, strong-single-signal review, freeze-not-shrink, confidence monotonicity,
additive ledger, baseline freeze on long leaks, orphan overlay rejection, queue limit, readiness."""
import json
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app import models as M
from app.config import SCENARIOS
from app.core import state
from app.fusion.ranker import build_queue
from app.ingest.loader import apply_holdout
from app.roles import temporal
from app.scenarios.replay import _replay_c, replay
from tests.conftest import by_dma


def test_scenario_b_collapses_to_three_incidents_and_still_verifies_first(db):
    replay(db, "B")
    d = by_dma(build_queue(db, use_cache=False))["DMA-DHN-003"]
    s = d["signals"]
    assert s["reports_raw_24h"] == 10 and s["reports_distinct_24h"] == 6
    assert 1 <= s["reports_incidents_24h"] <= 3
    assert "F1" in d["rules_fired"] and d["next_step"] == "field_verify" and d["confidence"] <= 0.40


def test_strong_single_source_signal_requires_review(db):
    apply_holdout(db)
    b = by_dma(build_queue(db, use_cache=False))["DMA-BRD-005"]
    assert b["next_step"] == "acoustic_verify"
    assert "F6" in b["rules_fired"] and b["review_required"]
    assert any("single-source" in c.lower() for c in b["caveats"])


def test_corroborated_leaks_do_not_fire_f6(db):
    q = by_dma(build_queue(db, use_cache=False))
    for dma in ("DMA-GUL-014", "DMA-MDP-007"):
        assert "F6" not in q[dma]["rules_fired"]


def test_freeze_not_shrink_under_stale_feeds(db):
    before = by_dma(build_queue(db, use_cache=False))
    replay(db, "C")
    after = by_dma(build_queue(db, use_cache=False))
    for dma in ("DMA-GUL-014", "DMA-MDP-007"):
        assert after[dma]["rank"] == before[dma]["rank"]            # rank kept on last-known data
        assert after[dma]["next_step"] == "acoustic_verify"
        assert after[dma]["data_freshness"]["rank_frozen_at"] is not None
        assert "F4" in after[dma]["rules_fired"] and after[dma]["review_required"]
    assert after["DMA-DHN-003"]["data_freshness"]["rank_frozen_at"] is None or \
        after["DMA-DHN-003"]["data_freshness"]["pressure_feed_status"] in ("stale", "offline")


def _conf_with_feed(db, status: str) -> float:
    db.execute(delete(M.FeedStatus).where(M.FeedStatus.dma_id == "DMA-GUL-014"))
    db.add(M.FeedStatus(sensor_id="PS-TEST-1", dma_id="DMA-GUL-014", feed_status=status,
                        last_live_at="2025-12-01T14:32:00Z", source="test"))
    db.flush()
    state.bump("test")
    return by_dma(build_queue(db, use_cache=False))["DMA-GUL-014"]["confidence"]


def test_confidence_is_monotone_live_stale_offline(db):
    live, stale, offline = (_conf_with_feed(db, s) for s in ("live", "stale", "offline"))
    assert live > stale > offline
    assert stale <= 0.45 and offline <= 0.30


@pytest.mark.parametrize("setup", [[], ["B"], ["C"], ["A"], ["D"], ["E"]])
def test_ledger_is_additive(db, setup):
    for sid in setup:
        replay(db, sid)
    for it in build_queue(db, use_cache=False):
        lg = it["ledger"]
        parts = lg["temporal"] + lg["hydraulic"] + lg["reports"] + lg["corroboration"] + lg["rule_adjustment"]
        assert abs(parts - lg["suspicion"]) <= 0.003, it["dma_id"]
        assert abs(lg["suspicion"] * lg["impact_multiplier"] - it["priority_score"]) <= 0.003, it["dma_id"]


def _series(days: int, leak_from: int, uplift: float) -> pd.DataFrame:
    rng = np.random.default_rng(3)
    rows = []
    for d in range(days):
        ts = (date(2025, 9, 1) + timedelta(days=d)).strftime("%Y-%m-%dT00:00:00Z")
        nf = 20 * (1 + rng.normal(0, 0.02)) * (1 + uplift if d >= leak_from else 1)
        cons = 1000 * (1 + rng.normal(0, 0.01))
        loss = 200 * (1 + rng.normal(0, 0.05)) + (nf - 20) * 24
        rows.append({"ts": ts, "metered_consumption_kl": cons, "night_flow_kl_h": nf, "inflow_kl": cons + loss,
                     "flags": "ok", "source": "generated"})
    return pd.DataFrame(rows)


def test_long_leak_is_not_absorbed_into_baseline():
    feat = temporal.compute_features(_series(days=80, leak_from=30, uplift=0.30))
    last = feat.iloc[-1].to_dict()          # 50 days into the leak, far beyond the 28-day window
    assert temporal.rule_label(last)["leak"]
    assert last["baseline_frozen_since"] is not None
    assert last["nf_base"] < 21.5           # still the pre-leak night flow (~20), not the leaking level (~26)


def test_repair_releases_the_freeze():
    df = _series(days=120, leak_from=30, uplift=0.30)
    df.loc[60:, "night_flow_kl_h"] = df.loc[60:, "night_flow_kl_h"] / 1.30
    df.loc[60:, "inflow_kl"] = df.loc[60:, "inflow_kl"] - 6 * 24
    feat = temporal.compute_features(df)
    assert not temporal.rule_label(feat.iloc[-1].to_dict())["leak"]


def test_overlay_for_dma_without_metrics_is_rejected(db, tmp_path):
    db.execute(delete(M.Metric).where(M.Metric.dma_id == "DMA-UTT-011"))
    db.flush()
    src = SCENARIOS / "scenario_c_stale_pressure" / "pressure_feed_status.json"
    payload = json.loads(src.read_text(encoding="utf-8"))
    payload["dma_metric_overlay"].append({"dma_id": "DMA-UTT-011", "ts": "2025-12-01T18:00:00Z",
                                          "data_quality_flags": ["stale"]})
    (tmp_path / "pressure_feed_status.json").write_text(json.dumps(payload), encoding="utf-8")
    counts, rejected, _ = _replay_c(db, tmp_path)
    assert rejected == 1 and counts["flag_overlays"] == 2
    assert db.scalars(select(M.FlagOverlay).where(M.FlagOverlay.dma_id == "DMA-UTT-011")).first() is None
    rej = db.scalars(select(M.RejectedRow).where(M.RejectedRow.entity == "dma_metric_overlay")).all()
    assert rej and "no metric rows" in rej[-1].reasons


def test_queue_limit_and_readiness(db):
    from app.main import app
    with TestClient(app) as c:
        assert c.get("/ready").status_code == 200
        top = c.get("/api/queue", params={"limit": 2}).json()
        assert len(top) == 2 and [i["rank"] for i in top] == [1, 2]
        assert c.get("/api/queue", params={"limit": 0}).status_code == 422


# ---- F7 and alert_bn ----------------------------------------------------------------------
def test_generated_baseline_is_never_high_confidence(db):
    for it in build_queue(db, use_cache=False):
        assert it["confidence_band"] != "high" and it["confidence"] <= 0.69
        assert "F7" in it["rules_fired"]
        assert any("generated history" in c for c in it["caveats"])


def _resolve(item, path):
    cur = item
    for part in path.split("."):
        assert part in cur, path
        cur = cur[part]
    return cur


@pytest.mark.parametrize("setup", [[], ["B"], ["C"], ["A"], ["D"], ["E"]])
def test_alert_bn_only_cites_real_fields(db, setup):
    for sid in setup:
        replay(db, sid)
    for it in build_queue(db, use_cache=False):
        a = it["alert_bn"]
        assert a["text"] and a["cites"]
        for path in a["cites"]:
            _resolve(it, path)


def test_alert_bn_numbers_come_from_signals(db):
    from app.fusion.alert_bn import bn
    replay(db, "B")
    replay(db, "C")
    q = by_dma(build_queue(db, use_cache=False))
    d = q["DMA-DHN-003"]
    assert f"{bn(d['signals']['reports_raw_24h'])}টি অভিযোগ" in d["alert_bn"]["text"]
    assert f"{bn(d['signals']['reports_incidents_24h'])}টি আলাদা ঘটনা" in d["alert_bn"]["text"]
    assert "যাচাই" in d["alert_bn"]["text"] and "মানুষের পর্যালোচনা প্রয়োজন" in d["alert_bn"]["text"]
    g = q["DMA-GUL-014"]
    assert bn(g["data_freshness"]["pressure_delay_min"]) in g["alert_bn"]["text"]
    assert bn(g["data_freshness"]["rank_frozen_at"][11:16]) in g["alert_bn"]["text"]
    assert "আস্থা কম" in g["alert_bn"]["text"]


def test_alert_bn_in_fallback_and_snapshot(db):
    from app.core.faults import set_fault
    build_queue(db, use_cache=False)            # fills the last-good snapshot
    set_fault("fusion", True)
    assert all(i["alert_bn"]["text"].startswith("সতর্কতা") for i in build_queue(db, use_cache=False))
    set_fault("fusion", False)
    set_fault("db", True)
    assert all("ডেটাবেস অনুপলব্ধ" in i["alert_bn"]["text"] for i in build_queue(db))
