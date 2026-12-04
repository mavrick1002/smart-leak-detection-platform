"""ROLE 2 - Hydraulic / stress.

Hybrid rules: pressure-event severity x recency decay x low-pressure bonus, plus age of open
leak-related work orders. Feed freshness (Scenario C) degrades the role per DMA:
  stale   -> factor frozen at last live reading, confidence x0.5
  offline -> factor from history only, confidence x0.25
"""
from __future__ import annotations

import math

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as M
from app.roles.base import RoleResult, clip01
from app.timeutil import hours_between

SEVERITY_W = {"low": 0.35, "medium": 0.65, "high": 1.0}
LEAK_WO_TYPES = {"suspected_leak", "pressure_survey"}
OPEN_STATES = {"open", "assigned", "in_progress", "escalated"}


def feed_info(session: Session, dma_id: str, as_of: str) -> dict:
    """Pressure feed freshness for a DMA: explicit feed status (Scenario C) wins over event metadata."""
    fs = session.scalars(select(M.FeedStatus).where(M.FeedStatus.dma_id == dma_id)).first()
    if fs is not None:
        delay = max(0, int(round(hours_between(fs.last_live_at, as_of) * 60)))
        return {"status": fs.feed_status, "last_live": fs.last_live_at, "delay_min": delay, "sensor_id": fs.sensor_id}
    ev = session.scalars(select(M.PressureEvent).where(M.PressureEvent.dma_id == dma_id)
                         .order_by(M.PressureEvent.ts_start.desc())).first()
    if ev is not None and ev.feed_status:
        return {"status": ev.feed_status, "last_live": None, "delay_min": None, "sensor_id": ev.sensor_id}
    return {"status": "unknown", "last_live": None, "delay_min": None, "sensor_id": None}


def run(session: Session, dma_ids: list[str], as_of: str) -> dict[str, RoleResult]:
    out: dict[str, RoleResult] = {}
    events = session.scalars(select(M.PressureEvent).where(M.PressureEvent.ts_start <= as_of)).all()
    wos = session.scalars(select(M.WorkOrder)).all()
    for dma_id in dma_ids:
        res = RoleResult()
        feed = feed_info(session, dma_id, as_of)
        res.extra["feed"] = feed
        horizon = feed["last_live"] if feed["status"] in ("stale", "offline") and feed["last_live"] else as_of
        p_score, active = 0.0, False
        for ev in (e for e in events if e.dma_id == dma_id and e.ts_start <= horizon):
            ongoing = ev.ts_end is None or ev.ts_end >= horizon
            # events are only known up to the last live reading (horizon); time still passes until as_of
            decay = 1.0 if ongoing else math.exp(-max(hours_between(ev.ts_end, as_of), 0) / 24.0)
            low_p = 1 + clip01((160 - ev.pressure_kpa) / 100) * 0.3
            s = clip01(SEVERITY_W.get(ev.severity, 0.5) * decay * low_p)
            if s > 0.05:
                when = "ongoing since " + ev.ts_start[11:16] + "Z " + ev.ts_start[:10] if ongoing \
                    else f"{ev.ts_start[:10]} {ev.ts_start[11:16]}-{ev.ts_end[11:16]}Z (ended {hours_between(ev.ts_end, as_of):.0f} h ago)"
                res.evidence.append(f"Pressure event {ev.event_id} {ev.severity} {ev.pressure_kpa:.0f} kPa, {when}")
            active = active or ongoing
            p_score = max(p_score, s)
        wo_score, oldest = 0.0, None
        for wo in (w for w in wos if w.dma_id == dma_id and w.status in OPEN_STATES):
            age_d = hours_between(wo.opened_at, as_of) / 24
            oldest = age_d if oldest is None else max(oldest, age_d)
            if wo.type in LEAK_WO_TYPES:
                wo_score = max(wo_score, clip01(age_d / 14))
                res.evidence.append(f"{wo.wo_id} {wo.type} {wo.status} for {age_d:.1f} d")
                if age_d >= 7:
                    res.patterns.append("aging_work_order")
        if p_score >= 0.15:
            res.patterns.insert(0, "pressure_event")
        res.signals = {"pressure_event_active": bool(active and p_score >= 0.15),
                       "oldest_open_wo_days": round(oldest, 1) if oldest is not None else None,
                       "pressure_delay_min": feed["delay_min"]}
        has_input = p_score > 0 or wo_score > 0 or feed["status"] != "unknown"
        if not has_input:
            res.score, res.confidence, res.status = None, 0.0, "no_data"
            res.caveats.append("No pressure sensor or open leak work order for this DMA")
            out[dma_id] = res
            continue
        res.score = round(clip01(0.65 * p_score + 0.35 * wo_score), 3)
        conf = 0.8
        if feed["status"] == "unknown":
            conf = 0.55
            res.caveats.append("No pressure sensor feed known for this DMA (work-order signal only)")
        elif feed["status"] == "stale":
            conf *= 0.5
            res.status = "degraded"
            res.caveats.append(f"Pressure feed {feed['sensor_id']} stale since {feed['last_live']} "
                               f"({feed['delay_min']} min delay); hydraulic factor frozen at last live reading")
        elif feed["status"] == "offline":
            conf *= 0.25
            res.status = "degraded"
            res.caveats.append(f"Pressure feed {feed['sensor_id']} OFFLINE since {feed['last_live']} "
                               f"({feed['delay_min']} min); current pressure unknown")
        res.confidence = round(conf, 3)
        out[dma_id] = res
    return out
