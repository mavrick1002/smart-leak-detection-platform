"""GET /api/status payload: global banners for the UI (degraded ingest, fallback, roles down)."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models as M
from app.config import MODEL_VERSION, POLICY_VERSION
from app.core.faults import FAULTS
from app.fusion.ranker import build_queue, last_build_meta
from app.scenarios.replay import active_scenarios, global_ingest_status
from app.timeutil import now_utc


def build_status(session: Session) -> dict:
    queue = build_queue(session)
    meta = last_build_meta()
    roles = {r: ("down" if r in meta.get("down", []) else "ok") for r in ("temporal", "hydraulic", "reports", "impact")}
    for it in queue:
        for r, st in it["role_status"].items():
            if st == "degraded" and roles.get(r) == "ok":
                roles[r] = "degraded"
    banners = []
    gis = global_ingest_status(session)
    if gis != "ok":
        banners.append({"level": "warning", "text": f"Pressure ingest {gis.upper()}: some DMAs run in degraded mode", "dma_id": None})
    for it in queue:
        f = it["data_freshness"]
        if f["pressure_feed_status"] in ("stale", "offline"):
            banners.append({"level": "warning", "dma_id": it["dma_id"],
                            "text": f"{it['dma_id']}: pressure feed {f['pressure_feed_status']} since {f['pressure_last_live']} "
                                    f"({f['pressure_delay_min']} min); confidence lowered, rank uses last known data"})
    if any(it["fallback"] for it in queue):
        banners.append({"level": "error", "dma_id": None,
                        "text": "FALLBACK RANKER ACTIVE: fusion/model unavailable; every item needs manual review"})
    down = [r for r, st in roles.items() if st == "down"]
    if down and not any(it["fallback"] for it in queue):
        banners.append({"level": "warning", "dma_id": None,
                        "text": f"{', '.join(d.capitalize() for d in down)} role DOWN: queue fused from {4 - len(down)}/4 roles"})
    if FAULTS.get("db"):
        banners.append({"level": "error", "dma_id": None, "text": "Database unavailable: read-only cached snapshot"})
    n_review = sum(it["review_required"] for it in queue)
    if n_review:
        banners.append({"level": "info", "dma_id": None, "text": f"{n_review} queue item(s) need human review; nothing is auto-dispatched"})
    counts = {
        "dmas": len(queue), "queue_items": len(queue), "review_required": n_review,
        "rejected_rows": session.scalar(select(func.count()).select_from(M.RejectedRow)) or 0,
        "metric_rows": session.scalar(select(func.count()).select_from(M.Metric)) or 0,
        "generated_rows": session.scalar(select(func.count()).select_from(M.Metric).where(M.Metric.source == "generated")) or 0,
        "reports": session.scalar(select(func.count()).select_from(M.Report)) or 0,
    }
    return {"as_of": queue[0]["as_of"] if queue else meta.get("as_of"), "policy_version": POLICY_VERSION,
            "model_version": MODEL_VERSION, "global_ingest_status": gis,
            "fallback_active": any(it["fallback"] for it in queue), "roles": roles, "faults": dict(FAULTS),
            "active_scenarios": active_scenarios(session), "counts": counts, "banners": banners,
            "last_refresh": now_utc()}
