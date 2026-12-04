from app import models as M
from app.fusion.ranker import build_queue
from app.ingest.loader import apply_holdout
from app.scenarios.replay import replay
from tests.conftest import by_dma


def test_baseline_ranking(db):
    q = by_dma(build_queue(db, use_cache=False))
    assert {q["DMA-GUL-014"]["rank"], q["DMA-MDP-007"]["rank"]} == {1, 2}
    for d in ("DMA-GUL-014", "DMA-MDP-007"):
        assert q[d]["next_step"] == "acoustic_verify" and q[d]["dispatchable_crew"] == "CREW-N1"
        assert "night_flow_uplift" in q[d]["pattern"]
    assert q["DMA-GUL-014"]["signals"]["night_flow_uplift_pct"] == 18.1
    assert q["DMA-JTR-002"]["rank"] > 2 and q["DMA-JTR-002"]["conflicts"]           # hospital but no meter signal
    assert "billing_artifact" in q["DMA-DHN-003"]["pattern"]


def test_crew_limit_respected(db):
    q = build_queue(db, use_cache=False)
    assert sum(1 for i in q if i["dispatchable_crew"] == "CREW-N1") <= 2
    assert all(i["dispatchable_crew"] != "CREW-N2" for i in q)                     # busy


def test_scenario_a_billing_artifact_not_leak(db):
    replay(db, "A")
    j = by_dma(build_queue(db, use_cache=False))["DMA-JTR-002"]
    assert "billing_artifact" in j["pattern"] and "night_flow_uplift" not in j["pattern"]
    assert j["next_step"] == "meter_audit_review" and j["review_required"] and j["confidence"] <= 0.55
    assert j["rank"] > 2


def test_scenario_b_verification_first(db):
    replay(db, "B")
    d = by_dma(build_queue(db, use_cache=False))["DMA-DHN-003"]
    assert d["next_step"] == "field_verify" and d["review_required"]
    assert d["confidence_band"] == "low" and d["confidence"] <= 0.40
    assert "report_cluster_unconfirmed" in d["pattern"] and d["conflicts"]
    assert d["signals"]["reports_raw_24h"] == 10 and d["signals"]["reports_distinct_24h"] == 6
    assert d["dispatchable_crew"] is None                                            # N1 used by the leaks


def test_scenario_c_degraded_mode(db):
    before = by_dma(build_queue(db, use_cache=False))
    replay(db, "C")
    after = by_dma(build_queue(db, use_cache=False))
    g, m = after["DMA-GUL-014"], after["DMA-MDP-007"]
    assert g["data_freshness"]["pressure_feed_status"] == "stale" and g["data_freshness"]["pressure_delay_min"] == 208
    assert m["data_freshness"]["pressure_feed_status"] == "offline" and m["data_freshness"]["pressure_delay_min"] == 475
    for d in ("DMA-GUL-014", "DMA-MDP-007"):
        assert after[d]["confidence_band"] == "low" and after[d]["review_required"]
        assert after[d]["confidence"] < before[d]["confidence"] - 0.2
        assert after[d]["data_freshness"]["metrics_ts"] == before[d]["data_freshness"]["metrics_ts"]   # original obs ts
        assert "stale_data" in after[d]["pattern"]
    assert after["DMA-DHN-003"]["confidence"] == before["DMA-DHN-003"]["confidence"]                   # live feed


def test_scenario_d_multi_cause(db):
    replay(db, "D")
    m = by_dma(build_queue(db, use_cache=False))["DMA-MDP-007"]
    assert {"night_flow_uplift", "demand_surge"} <= set(m["pattern"])
    assert "multi-cause" in m["headline"]
    assert any(a["hypothesis"] == "demand_surge" and a["verdict"] == "partial" for a in m["alternatives"])


def test_scenario_e_closure_and_rank_refresh(db):
    before = by_dma(build_queue(db, use_cache=False))["DMA-GUL-014"]
    replay(db, "E")
    wo = db.get(M.WorkOrder, "WO-8831")
    assert wo.status == "closed" and wo.assignee_role == "crew_lead_night" and wo.resolution_code == "leak_repaired"
    audit = db.execute(__import__("sqlalchemy").text(
        "select from_status, to_status, details_json from audit_log where entity_id='WO-8831'")).all()
    assert audit and audit[0][0] == "open" and audit[0][1] == "closed" and "crew_lead_night" in audit[0][2]
    after = by_dma(build_queue(db, use_cache=False))["DMA-GUL-014"]
    assert after["priority_score"] < before["priority_score"] / 2 and after["rank"] > before["rank"]
    assert "night_flow_uplift" not in after["pattern"]


def test_scenarios_b_and_c_together(db):
    replay(db, "B")
    replay(db, "C")
    q = by_dma(build_queue(db, use_cache=False))
    assert q["DMA-DHN-003"]["next_step"] == "field_verify"
    assert q["DMA-GUL-014"]["confidence_band"] == "low"


def test_holdout_injection(db):
    apply_holdout(db)
    q = by_dma(build_queue(db, use_cache=False))
    assert "night_flow_uplift" in q["DMA-BRD-005"]["pattern"]
    assert q["DMA-UTT-011"]["pattern"] == ["normal"]
