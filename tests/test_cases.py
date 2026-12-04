"""Person B's platform backend: health, cases, audit, faults, Scenario E case sync (in-process API)."""
from fastapi.testclient import TestClient

from app.main import app


def fresh(c):
    for r in ("temporal", "hydraulic", "reports", "impact", "fusion", "db"):
        c.post("/api/admin/faults", json={"role": r, "down": False})
    assert c.post("/api/reset").status_code == 200


def test_health_version_ready():
    with TestClient(app) as c:
        fresh(c)
        assert c.get("/health").json()["status"] == "ok"
        assert c.get("/ready").json()["status"] == "ready"
        assert c.get("/version").json()["policy_version"].startswith("fusion-")


def test_case_flow_review_guard_and_audit():
    with TestClient(app) as c:
        fresh(c)
        cid = c.post("/api/cases", json={"dma_id": "DMA-GUL-014", "title": "t", "next_step": "acoustic_verify",
                                         "confidence": 0.55, "wo_id": "WO-8831"}).json()["case_id"]
        assert c.post(f"/api/cases/{cid}/action", json={"action": "assign", "actor": "coordinator"}).status_code == 409
        r = c.post(f"/api/cases/{cid}/action", json={"action": "assign", "actor": "coordinator", "owner": "crew_lead_night",
                                                     "sent_to": "CREW-N1"})
        assert r.status_code == 409 and "review" in r.json()["detail"]
        r = c.post(f"/api/cases/{cid}/action", json={"action": "assign", "actor": "coordinator", "owner": "crew_lead_night",
                                                     "sent_to": "CREW-N1", "confirm_review": True}).json()
        assert r["status"] == "assigned" and r["owner"] == "crew_lead_night" and r["sent_to"] == "CREW-N1"
        assert c.post(f"/api/cases/{cid}/action", json={"action": "close", "actor": "x"}).status_code == 409
        assert [a["action"] for a in c.get(f"/api/cases/{cid}/audit").json()] == ["create", "assign"]
        assert c.post("/api/cases", json={"dma_id": "DMA-GUL-014", "title": "dup"}).status_code == 409


def test_invalid_dma_rejected():
    with TestClient(app) as c:
        assert c.post("/api/cases", json={"dma_id": "DMA-XXX-9", "title": "t"}).status_code == 422


def test_scenario_e_resolves_linked_case_and_keeps_owner():
    with TestClient(app) as c:
        fresh(c)
        cid = c.post("/api/cases", json={"dma_id": "DMA-GUL-014", "title": "t", "confidence": 0.7,
                                         "wo_id": "WO-8831"}).json()["case_id"]
        c.post(f"/api/cases/{cid}/action", json={"action": "assign", "actor": "coordinator",
                                                 "owner": "crew_lead_night", "sent_to": "CREW-N1"})
        assert c.post("/api/scenarios/E/replay").status_code == 200
        case = c.get(f"/api/cases/{cid}").json()
        assert case["status"] == "resolved" and case["owner"] == "crew_lead_night"
        last = c.get(f"/api/cases/{cid}/audit").json()[-1]
        assert last["action"] == "work_order_closed" and "WO-8831 closed (leak_repaired)" in last["note"]
        wo = [a for a in c.get("/api/audit").json() if a["entity_type"] == "work_order"][0]
        assert wo["to_status"] == "closed" and wo["details"]["owner_preserved"] == "crew_lead_night"
        assert c.post(f"/api/cases/{cid}/action", json={"action": "close", "actor": "coordinator"}).json()["status"] == "closed"


def test_reset_clears_cases_and_audit():
    with TestClient(app) as c:
        fresh(c)
        c.post("/api/cases", json={"dma_id": "DMA-MDP-007", "title": "t"})
        fresh(c)
        assert c.get("/api/cases").json() == [] and c.get("/api/audit").json() == []


def test_fusion_fault_gives_fallback_and_db_fault_gives_snapshot():
    with TestClient(app) as c:
        fresh(c)
        c.post("/api/admin/faults", json={"role": "fusion", "down": True})
        assert all(i["fallback"] and i["review_required"] for i in c.get("/api/queue").json())
        c.post("/api/admin/faults", json={"role": "fusion", "down": False})
        c.get("/api/queue")
        c.post("/api/admin/faults", json={"role": "db", "down": True})
        assert c.get("/api/queue").status_code == 200
        assert c.get("/health").json()["status"] == "degraded"
        assert any("Database unavailable" in b["text"] for b in c.get("/api/status").json()["banners"])
        c.post("/api/admin/faults", json={"role": "db", "down": False})


def test_metrics_expose_both_teams():
    with TestClient(app) as c:
        m = c.get("/metrics").text
        for name in ("nrw_queue_cache_total", "nrw_case_events_total", "nrw_audit_events_total", "http_requests_total"):
            assert name in m
