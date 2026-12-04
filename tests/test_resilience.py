import pytest

from app.core.faults import FAULTS, set_fault
from app.fusion.ranker import build_queue
from tests.conftest import by_dma


def test_one_role_down_fuses_remaining(db):
    set_fault("reports", True)
    q = by_dma(build_queue(db, use_cache=False))
    g = q["DMA-GUL-014"]
    assert g["role_status"]["reports"] == "down" and g["factors"]["reports"] is None
    assert g["review_required"] and g["confidence"] <= 0.6
    assert any("fused 3/4" in c for c in g["caveats"])
    assert not g["fallback"]


def test_fusion_down_uses_fallback(db):
    set_fault("fusion", True)
    q = build_queue(db, use_cache=False)
    assert all(i["fallback"] and i["review_required"] and i["confidence"] <= 0.3 for i in q)
    assert all(i["dispatchable_crew"] is None for i in q)


def test_role_exception_is_contained(db, monkeypatch):
    from app.roles import hydraulic
    monkeypatch.setattr(hydraulic, "run", lambda *a, **k: 1 / 0)
    q = by_dma(build_queue(db, use_cache=False))
    assert q["DMA-GUL-014"]["role_status"]["hydraulic"] == "down"
    assert q["DMA-GUL-014"]["rank"] in (1, 2)


def test_db_fault_serves_snapshot(db):
    build_queue(db)                           # warm the last-good snapshot
    set_fault("db", True)
    q = build_queue()
    assert q and all(i["review_required"] for i in q)
    assert "DATABASE UNAVAILABLE" in q[0]["caveats"][0]


def test_unknown_fault_rejected():
    with pytest.raises(KeyError):
        set_fault("nope", True)
    assert "nope" not in FAULTS
