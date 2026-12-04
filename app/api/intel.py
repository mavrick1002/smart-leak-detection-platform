"""Person A's API router. Person B mounts it with:   app.include_router(intel.router)

GET  /api/queue                    ranked queue (contract: docs/schemas/queue.schema.json)
GET  /api/status                   banners, roles, faults, counts
GET  /api/dma/{dma_id}             DMA detail (history for charts, reports, WOs, sites, boundary)
GET  /api/scenarios                scenario catalogue
POST /api/scenarios/{sid}/replay   replay A..E
POST /api/reset                    wipe + reload baseline
GET  /api/ingest/rejections        rejected rows with reasons
POST /api/ingest/invalid-test      ingest samples/invalid_ingest.csv (all rows must be rejected)
POST /api/ingest/holdout           apply samples/holdout_injection.csv (self-test)
"""
from __future__ import annotations

import json

import numpy as np
from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from app import models as M
from app.bootstrap import reset_all
from app.config import BASELINE_WINDOW_DAYS
from app.db import session_scope
from app.fusion.ranker import build_queue, effective_as_of
from app.fusion.status import build_status
from app.ingest.loader import apply_holdout, run_invalid_ingest_test
from app.roles import reports as reports_role
from app.roles import temporal
from app.roles.hydraulic import feed_info
from app.roles.reports import haversine_m
from app.scenarios import replay as scen

router = APIRouter(tags=["intelligence"])


def _f(x):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), 2)


@router.get("/ready")
def ready() -> dict:
    """Readiness probe (Docker / compose healthcheck): 200 only when master data is loaded and the
    decision tree is available; 503 otherwise. /health stays a pure liveness check."""
    from sqlalchemy import func
    try:
        with session_scope() as s:
            n_dma = s.scalar(select(func.count()).select_from(M.Dma)) or 0
            n_metric = s.scalar(select(func.count()).select_from(M.Metric)) or 0
        temporal.get_tree()
    except Exception as exc:  # noqa: BLE001 - any failure means "not ready"
        raise HTTPException(status_code=503, detail=f"not ready: {type(exc).__name__}")
    if not n_dma or not n_metric:
        raise HTTPException(status_code=503, detail="not ready: data not loaded")
    return {"status": "ready", "dmas": n_dma, "metric_rows": n_metric}


@router.get("/api/queue")
def get_queue(limit: int | None = Query(None, ge=1, le=500, description="Return only the top N items")) -> list[dict]:
    try:
        items = build_queue()
        return items[:limit] if limit else items
    except RuntimeError as exc:  # DB fault and no snapshot yet
        raise HTTPException(status_code=503, detail=str(exc))


@router.get("/api/status")
def get_status() -> dict:
    with session_scope() as s:
        return build_status(s)


@router.get("/api/dma/{dma_id}")
def get_dma(dma_id: str) -> dict:
    with session_scope() as s:
        d = s.get(M.Dma, dma_id)
        if d is None:
            raise HTTPException(status_code=404, detail=f"unknown DMA {dma_id}")
        as_of = effective_as_of(s)
        df = temporal.load_metrics(s)
        g = df[(df["dma_id"] == dma_id) & (df["ts"] <= as_of)]
        feat = temporal.compute_features(g) if len(g) else None
        metrics = []
        if feat is not None:
            for r in feat.to_dict("records"):
                metrics.append({"ts": r["ts"], "metered_consumption_kl": _f(r["metered_consumption_kl"]),
                                "night_flow_kl_h": _f(r["night_flow_kl_h"]), "inflow_kl": _f(r["inflow_kl"]),
                                "apparent_loss_kl": _f(r["loss"]), "data_quality_flags": str(r["flags"]).split("|"),
                                "source": r["source"], "is_intraday": not bool(r["daily"])})
        last = feat.iloc[-1] if feat is not None and len(feat) else None
        baseline = {"window_days": BASELINE_WINDOW_DAYS,
                    "night_flow_median": _f(last["nf_base"]) if last is not None else None,
                    "apparent_loss_median": _f(last["loss_base"]) if last is not None else None,
                    "generated_share": _f(last["gen_share"]) if last is not None else None,
                    "frozen_since": (last.get("baseline_frozen_since") or None) if last is not None else None}
        reps = [{k: v for k, v in r.items()} for r in reports_role.analyze(s, as_of) if r["dma_id"] == dma_id]
        wos = [{c: getattr(w, c) for c in ("wo_id", "opened_at", "type", "status", "priority_hint", "sla_hours_remaining",
                                           "assignee_role", "closed_at", "resolution_code", "notes")}
               for w in s.scalars(select(M.WorkOrder).where(M.WorkOrder.dma_id == dma_id)).all()]
        pes = [{c: getattr(p, c) for c in ("event_id", "ts_start", "ts_end", "severity", "pressure_kpa", "sensor_id", "feed_status")}
               for p in s.scalars(select(M.PressureEvent).where(M.PressureEvent.dma_id == dma_id)).all()]
        sites = [{"site_id": x.site_id, "name": x.name, "site_type": x.site_type, "lat": x.lat, "lon": x.lon,
                  "distance_m": int(round(haversine_m(d.centroid_lat, d.centroid_lon, x.lat, x.lon)))}
                 for x in s.scalars(select(M.CriticalSite)).all()
                 if x.dma_id == dma_id or haversine_m(d.centroid_lat, d.centroid_lon, x.lat, x.lon) <= 400]
        dma = {c: getattr(d, c) for c in ("dma_id", "name", "zone_code", "centroid_lat", "centroid_lon",
                                          "population_est", "pipe_km_est", "parent_dma_id")}
        feed = feed_info(s, dma_id, as_of)
    item = next((i for i in build_queue() if i["dma_id"] == dma_id), None)
    return {"dma": dma, "metrics": metrics, "baseline": baseline, "reports": reps, "work_orders": wos,
            "pressure_events": pes, "critical_sites": sites, "feed_status": feed,
            "boundary": json.loads(d.boundary_geojson) if d.boundary_geojson else None, "queue_item": item}


@router.get("/api/scenarios")
def list_scenarios() -> list[dict]:
    with session_scope() as s:
        return scen.catalog(s)


@router.post("/api/scenarios/{sid}/replay")
def replay_scenario(sid: str) -> dict:
    try:
        with session_scope() as s:
            return scen.replay(s, sid)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/api/reset")
def reset() -> dict:
    return reset_all()


@router.get("/api/ingest/rejections")
def rejections() -> list[dict]:
    with session_scope() as s:
        rows = s.scalars(select(M.RejectedRow).order_by(M.RejectedRow.id)).all()
        return [{"id": r.id, "source_file": r.source_file, "entity": r.entity, "row_number": r.row_number,
                 "reasons": json.loads(r.reasons), "raw": json.loads(r.raw), "rejected_at": r.rejected_at} for r in rows]


@router.post("/api/ingest/invalid-test")
def invalid_test() -> dict:
    with session_scope() as s:
        return run_invalid_ingest_test(s)


@router.post("/api/ingest/holdout")
def holdout() -> dict:
    with session_scope() as s:
        rows = apply_holdout(s)
    q = build_queue()
    return {"applied": [{"dma_id": r["dma_id"], "ts": r["ts"], "night_flow_kl_h": r["night_flow_kl_h"]} for r in rows],
            "result": [{k: i[k] for k in ("rank", "dma_id", "pattern", "next_step", "confidence")}
                       for i in q if i["dma_id"] in {r["dma_id"] for r in rows}]}
