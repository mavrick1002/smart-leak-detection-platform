"""ROLE 4 - Impact ranker (multi-criteria).

impact = 0.35*loss + 0.30*critical sites (<=400 m) + 0.15*population + 0.20*SLA urgency
loss band (kL/day) = [excess apparent loss, excess night flow x 24], only when the temporal role
sees physical-loss evidence (never from a billing artifact).
SLA assumption: sla_hours_remaining in work_orders.csv is valid at the snapshot time
DEFAULT_AS_OF; later as_of values subtract the elapsed hours.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as M
from app.config import CRITICAL_SITE_RADIUS_M, DEFAULT_AS_OF
from app.roles.base import RoleResult, clip01
from app.roles.reports import haversine_m
from app.timeutil import hours_between

SITE_W = {"hospital": 1.0, "clinic": 0.8, "school": 0.6, "other": 0.3}
OPEN_STATES = {"open", "assigned", "in_progress", "escalated"}
LOSS_CAP_KL = 150.0


def run(session: Session, dma_ids: list[str], as_of: str, temporal: dict[str, RoleResult] | None) -> dict[str, RoleResult]:
    dmas = {d.dma_id: d for d in session.scalars(select(M.Dma)).all()}
    max_pop = max((d.population_est or 0) for d in dmas.values()) or 1
    sites = session.scalars(select(M.CriticalSite)).all()
    wos = session.scalars(select(M.WorkOrder)).all()
    elapsed_h = max(0.0, hours_between(DEFAULT_AS_OF, as_of))
    out: dict[str, RoleResult] = {}
    for dma_id in dma_ids:
        d = dmas[dma_id]
        res = RoleResult()
        # ---- loss band -------------------------------------------------------------------
        band, loss_score = None, 0.0
        t = (temporal or {}).get(dma_id)
        if t is None:
            res.caveats.append("Temporal role unavailable: loss impact not estimated")
        elif t.extra.get("leak") and t.signals:
            s = t.signals
            ex_loss = max(0.0, s["apparent_loss_kl"] - s["apparent_loss_baseline_kl"])
            ex_nf = max(0.0, (s["night_flow_kl_h"] - s["night_flow_baseline_kl_h"]) * 24)
            lo, hi = sorted([ex_loss, ex_nf])
            loss_score = clip01(hi / LOSS_CAP_KL)   # scored on the point band: uncertainty must never raise priority
            if t.status == "degraded":   # stale / estimated inputs: say so by widening the shown band, not hiding it
                lo, hi = lo * 0.75, hi * 1.25
                res.caveats.append("Loss band widened by 25% each side: temporal inputs are stale or estimated")
            band = [round(lo), round(hi)]
            res.evidence.append(f"Suspected loss band {band[0]}-{band[1]} kL/day (excess apparent loss vs night-flow x 24)")
        # ---- critical sites --------------------------------------------------------------
        near = []
        for s in sites:
            dist = haversine_m(d.centroid_lat, d.centroid_lon, s.lat, s.lon)
            if dist <= CRITICAL_SITE_RADIUS_M or s.dma_id == dma_id:
                near.append({"site_id": s.site_id, "name": s.name, "site_type": s.site_type, "distance_m": int(round(dist))})
        near.sort(key=lambda x: x["distance_m"])
        within = [x for x in near if x["distance_m"] <= CRITICAL_SITE_RADIUS_M]
        site_score = clip01(sum(SITE_W.get(x["site_type"], 0.3) for x in within))
        for x in within:
            res.evidence.append(f"{x['site_type'].capitalize()} {x['site_id']} ({x['name']}) {x['distance_m']} m from DMA centroid")
        # ---- population ------------------------------------------------------------------
        pop_score = (d.population_est or 0) / max_pop
        # ---- SLA urgency -----------------------------------------------------------------
        slas = [w.sla_hours_remaining - elapsed_h for w in wos
                if w.dma_id == dma_id and w.status in OPEN_STATES and w.sla_hours_remaining is not None]
        min_sla = min(slas) if slas else None
        sla_score = 0.0 if min_sla is None else clip01(1 - min_sla / 120)
        if min_sla is not None:
            res.evidence.append(f"Tightest open work-order SLA: {min_sla:.0f} h remaining" + (" (BREACHED)" if min_sla <= 0 else ""))
        res.score = round(clip01(0.35 * loss_score + 0.30 * site_score + 0.15 * pop_score + 0.20 * sla_score), 3)
        res.confidence = 0.75 if t is not None else 0.45
        res.signals = {"est_loss_band_kl_day": band, "critical_sites_within_400m": len(within),
                       "min_sla_hours_remaining": round(min_sla, 1) if min_sla is not None else None}
        res.extra = {"critical_sites": within, "population_est": d.population_est,
                     "components": {"loss": round(loss_score, 3), "sites": round(site_score, 3),
                                    "population": round(pop_score, 3), "sla": round(sla_score, 3)}}
        out[dma_id] = res
    return out
