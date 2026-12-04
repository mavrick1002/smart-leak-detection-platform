"""build_queue(): roles -> fusion -> ranking under crew limits -> /api/queue contract (v1).

Resilience:
  * a role listed in FAULTS (or raising) is skipped; fusion uses the remaining roles and says so
  * FAULTS["fusion"] (or a fusion exception) -> fallback_queue(): rule-only ordering, all items
    review_required, confidence low
Performance: results are cached per (data version, faults, as_of) so the load-test path is cheap.
"""
from __future__ import annotations

import copy
import json
import logging
import threading
import time

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app import models as M
from app.config import DEFAULT_AS_OF, MODEL_VERSION, POLICY_VERSION
from app.core import state
from app.core.faults import FAULTS
from app.core.metrics import (FALLBACK_ACTIVE, FUSION_DECISIONS, PRESSURE_FEED_DELAY, QUEUE_BUILD_LATENCY,
                              QUEUE_CACHE, QUEUE_REVIEW_REQUIRED, ROLE_LATENCY, ROLE_RUNS)
from app.db import SessionLocal
from app.fusion.alert_bn import build_alert_bn
from app.fusion.policy import ROLES, fuse
from app.roles import hydraulic, impact, reports, temporal
from app.roles.base import RoleResult
from app.timeutil import hours_between, now_utc

log = logging.getLogger("nrw.fusion")

CREW_NEEDS = {"acoustic_verify": ["acoustic_survey"], "field_verify": ["acoustic_survey", "pressure_survey"],
              "meter_audit_review": [], "dma_review": [], "monitor": []}
_cache: dict = {}
_cache_lock = threading.Lock()
_build_lock = threading.RLock()
_last_meta: dict = {}


# ------------------------------------------------------------------------------------------
def effective_as_of(session: Session) -> str:
    """max(DEFAULT_AS_OF, newest operational timestamp). Generated history never moves the clock."""
    cands = [DEFAULT_AS_OF]
    cands.append(session.scalar(select(func.max(M.Metric.ts)).where(M.Metric.source != "generated")))
    cands.append(session.scalar(select(func.max(M.Report.ts))))
    cands.append(session.scalar(select(func.max(M.FeedStatus.last_live_at))))
    cands.append(session.scalar(select(func.max(M.FlagOverlay.applies_at))))
    cands.append(session.scalar(select(func.max(M.WorkOrder.closed_at))))
    return max(c for c in cands if c)


def _work_orders(session: Session, as_of: str) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for w in session.scalars(select(M.WorkOrder).order_by(M.WorkOrder.opened_at)).all():
        end = w.closed_at if w.status == "closed" and w.closed_at else as_of
        out.setdefault(w.dma_id, []).append({
            "wo_id": w.wo_id, "type": w.type, "status": w.status,
            "age_days": round(max(0.0, hours_between(w.opened_at, end)) / 24, 1),
            "sla_hours_remaining": None if w.status == "closed" or w.sla_hours_remaining is None
            else round(w.sla_hours_remaining - max(0.0, hours_between(DEFAULT_AS_OF, as_of)), 1),
            "assignee_role": w.assignee_role})
    return out


def _run_role(name: str, fn, *args):
    if FAULTS.get(name):
        ROLE_RUNS.labels(role=name, status="down").inc()
        return None, "fault injected"
    t0 = time.perf_counter()
    try:
        result = fn(*args)
        ROLE_RUNS.labels(role=name, status="ok").inc()
        return result, None
    except Exception as exc:  # role failure must never take the queue down
        ROLE_RUNS.labels(role=name, status="error").inc()
        log.exception("role_failed", extra={"event": "role_failed", "role": name})
        return None, f"{type(exc).__name__}: {exc}"
    finally:
        ROLE_LATENCY.labels(role=name).observe(time.perf_counter() - t0)


def run_roles(session: Session, dma_ids: list[str], as_of: str) -> tuple[dict, dict, list]:
    results: dict[str, dict[str, RoleResult] | None] = {}
    errors: dict[str, str] = {}
    t, err = _run_role("temporal", temporal.run, session, dma_ids, as_of)
    results["temporal"] = t; errors["temporal"] = err
    h, err = _run_role("hydraulic", hydraulic.run, session, dma_ids, as_of)
    results["hydraulic"] = h; errors["hydraulic"] = err
    rep, err = _run_role("reports", reports.run, session, dma_ids, as_of)
    report_rows = rep[1] if rep else []
    results["reports"] = rep[0] if rep else None; errors["reports"] = err
    i, err = _run_role("impact", impact.run, session, dma_ids, as_of, t)
    results["impact"] = i; errors["impact"] = err
    return results, {k: v for k, v in errors.items() if v}, report_rows


# ------------------------------------------------------------------------------------------
def _assemble(item: dict, roles: dict, dma_id: str, wos: list[dict]) -> dict:
    """Merge role signals into the contract's signals / data_freshness blocks."""
    t = (roles.get("temporal") or {}).get(dma_id)
    h = (roles.get("hydraulic") or {}).get(dma_id)
    r = (roles.get("reports") or {}).get(dma_id)
    i = (roles.get("impact") or {}).get(dma_id)
    ts, hs, rs, is_ = (x.signals if x else {} for x in (t, h, r, i))
    open_wos = [w for w in wos if w["status"] != "closed"]
    feed = (h.extra.get("feed") if h else None) or {"status": "unknown", "last_live": None, "delay_min": None}
    item["signals"] = {
        "night_flow_kl_h": ts.get("night_flow_kl_h"), "night_flow_baseline_kl_h": ts.get("night_flow_baseline_kl_h"),
        "night_flow_uplift_pct": ts.get("night_flow_uplift_pct"), "apparent_loss_kl": ts.get("apparent_loss_kl"),
        "apparent_loss_baseline_kl": ts.get("apparent_loss_baseline_kl"),
        "est_loss_band_kl_day": is_.get("est_loss_band_kl_day"),
        "reports_raw_24h": int(rs.get("reports_raw_24h") or 0), "reports_distinct_24h": int(rs.get("reports_distinct_24h") or 0),
        "reports_incidents_24h": int(rs.get("reports_incidents_24h") or 0),
        "reports_raw_6h": int(rs.get("reports_raw_6h") or 0), "social_share": rs.get("social_share"),
        "oldest_open_wo_days": max((w["age_days"] for w in open_wos), default=None),
        "min_sla_hours_remaining": is_.get("min_sla_hours_remaining"),
        "critical_sites_within_400m": int(is_.get("critical_sites_within_400m") or 0),
        "pressure_event_active": bool(hs.get("pressure_event_active", False)),
        "pressure_delay_min": feed.get("delay_min"),
    }
    item["work_orders"] = wos
    item["critical_sites"] = (i.extra.get("critical_sites") if i else []) or []
    item["data_freshness"] = {
        "metrics_ts": t.extra.get("metrics_ts") if t else None,
        "metrics_flags": t.extra.get("metrics_flags", []) if t else [],
        "pressure_feed_status": feed["status"] if feed["status"] in ("live", "stale", "offline") else "unknown",
        "pressure_last_live": feed.get("last_live"), "pressure_delay_min": feed.get("delay_min"),
        "reports_last_ts": rs.get("reports_last_ts"),
        "rank_frozen_at": item.get("rank_frozen_at"),
    }
    return item


def assign_crews(session: Session, items: list[dict], as_of: str) -> None:
    crews = session.scalars(select(M.Crew).order_by(M.Crew.crew_id)).all()
    in_window = any(c.shift_start <= as_of < c.shift_end for c in crews)
    roster_note = "" if in_window else " (roster covers the 2025-12-01 shifts only; availability assumed unchanged)"
    cap = {c.crew_id: (c.max_jobs_per_shift if c.status == "available" else 0) for c in crews}
    used = {c.crew_id: 0 for c in crews}
    for it in items:
        needs = CREW_NEEDS[it["next_step"]]
        it["dispatchable_crew"] = None
        if not needs:
            if it["next_step"] == "meter_audit_review":
                ma = next((c for c in crews if c.crew_type == "meter_audit"), None)
                it["crew_note"] = ("Desk task for meter_audit_team" + (f" ({ma.crew_id} {ma.status}, shift "
                                   f"{ma.shift_start[11:16]}-{ma.shift_end[11:16]}Z)" if ma else "") + roster_note)
            elif it["next_step"] == "dma_review":
                it["crew_note"] = "Analyst desk review; no crew needed"
            else:
                it["crew_note"] = "No crew needed"
            continue
        cands = [c for c in crews if c.crew_type in needs and cap[c.crew_id] - used[c.crew_id] > 0]
        cands.sort(key=lambda c: (c.base_zone_code != it["zone_code"], needs.index(c.crew_type)))
        if cands:
            c = cands[0]
            used[c.crew_id] += 1
            it["dispatchable_crew"] = c.crew_id
            gate = "after human review" if it["review_required"] else "on coordinator confirmation"
            it["crew_note"] = (f"{c.crew_name} ({c.crew_id}) can take this: job {used[c.crew_id]}/{c.max_jobs_per_shift} "
                               f"this shift, {gate}; never auto-dispatched" + roster_note)
        else:
            why = []
            for c in crews:
                if c.crew_type in needs:
                    why.append(f"{c.crew_id} at capacity ({used[c.crew_id]}/{c.max_jobs_per_shift})"
                               if c.status == "available" else f"{c.crew_id} {c.status}")
            extra = " Verification can start by phone call-back." if it["next_step"] == "field_verify" else ""
            it["crew_note"] = "No suitable crew free: " + ", ".join(why) + "." + extra + roster_note


# ------------------------------------------------------------------------------------------
def fallback_queue(session: Session, as_of: str, reason: str, wos_by_dma: dict, dmas: list) -> list[dict]:
    """Rule-only ordering used when fusion/models are unavailable. Always review_required."""
    hint_w = {"high": 1.0, "medium": 0.6, "low": 0.3}
    site_dmas = {s.dma_id for s in session.scalars(select(M.CriticalSite)).all()}
    items = []
    for d in dmas:
        wos = wos_by_dma.get(d.dma_id, [])
        wo_rows = session.scalars(select(M.WorkOrder).where(M.WorkOrder.dma_id == d.dma_id,
                                                            M.WorkOrder.status != "closed")).all()
        wo_s = max((hint_w.get(w.priority_hint or "low", 0.3) for w in wo_rows), default=0.0)
        n_rep = session.scalar(select(func.count()).select_from(M.Report).where(
            M.Report.dma_id_hint == d.dma_id, M.Report.ts <= as_of, M.Report.ts > _minus_hours(as_of, 24))) or 0
        score = round(0.4 * wo_s + 0.3 * min(n_rep / 5, 1) + 0.3 * (d.dma_id in site_dmas), 3)
        item = {
            "dma_id": d.dma_id, "dma_name": d.name, "zone_code": d.zone_code, "lat": d.centroid_lat, "lon": d.centroid_lon,
            "priority_score": score, "confidence": 0.25, "confidence_band": "low", "review_required": True,
            "auto_dispatch": False, "fallback": True, "pattern": ["normal"],
            "headline": "FALLBACK ordering (rules only): fusion/model unavailable, manual review required",
            "factors": {k: None for k in ROLES}, "role_status": {k: "down" for k in ROLES},
            "evidence": [f"Open work-order priority hint score {wo_s:.1f}", f"{n_rep} raw reports with this DMA hint in 24 h",
                         "Critical site in DMA" if d.dma_id in site_dmas else "No critical site listed"],
            "conflicts": [], "caveats": [f"Fallback ranker active ({reason}); no anomaly/fusion analysis"],
            "alternatives": [{"hypothesis": "physical_leak", "verdict": "unknown", "reason": "models unavailable"}],
            "human_decisions": ["Manually review every item; no dispatch recommendation is made in fallback mode"],
            "next_step": "dma_review", "next_step_label": "NRW analyst: DMA water-balance review before any dispatch",
            "rules_fired": ["FALLBACK"], "ledger": None,
            "policy_version": POLICY_VERSION + "/fallback", "model_version": "none", "as_of": as_of,
        }
        _assemble(item, {}, d.dma_id, wos)
        item["dispatchable_crew"], item["crew_note"] = None, "Fallback mode: crew suggestions disabled"
        items.append(item)
    items.sort(key=lambda x: (-x["priority_score"], x["dma_id"]))
    for n, it in enumerate(items, 1):
        it["rank"] = n
    return items


def _minus_hours(ts: str, h: float) -> str:
    from datetime import timedelta
    from app.timeutil import fmt, parse_ts
    return fmt(parse_ts(ts) - timedelta(hours=h))


# ------------------------------------------------------------------------------------------
def _order(item: dict) -> dict:
    keys = ["rank", "dma_id", "dma_name", "zone_code", "lat", "lon", "priority_score", "confidence", "confidence_band",
            "review_required", "auto_dispatch", "fallback", "pattern", "headline", "factors", "role_status", "signals",
            "evidence", "conflicts", "caveats", "alternatives", "human_decisions", "next_step", "next_step_label",
            "alert_bn", "rules_fired", "ledger", "dispatchable_crew", "crew_note", "work_orders", "critical_sites", "data_freshness", "as_of",
            "policy_version", "model_version"]
    return {k: item[k] for k in keys}


def _build(session: Session) -> tuple[list[dict], dict]:
    as_of = effective_as_of(session)
    dmas = session.scalars(select(M.Dma).order_by(M.Dma.dma_id)).all()
    dma_ids = [d.dma_id for d in dmas]
    wos_by_dma = _work_orders(session, as_of)
    roles, errors, _ = run_roles(session, dma_ids, as_of)
    down = {k for k in ROLES if roles.get(k) is None}
    meta = {"as_of": as_of, "role_errors": errors, "down": sorted(down), "fallback": False}

    if FAULTS.get("fusion") or len(down) >= 3:
        reason = "fusion fault injected" if FAULTS.get("fusion") else f"{len(down)} roles down"
        items = fallback_queue(session, as_of, reason, wos_by_dma, dmas)
        meta["fallback"] = True
    else:
        try:
            items = []
            for d in dmas:
                per = {k: (roles[k].get(d.dma_id) if roles.get(k) else None) for k in ROLES}
                it = fuse({"dma_id": d.dma_id, "name": d.name, "zone_code": d.zone_code,
                           "centroid_lat": d.centroid_lat, "centroid_lon": d.centroid_lon},
                          per, down, wos_by_dma.get(d.dma_id, []), as_of)
                items.append(_assemble(it, roles, d.dma_id, wos_by_dma.get(d.dma_id, [])))
            items.sort(key=lambda x: (-x["priority_score"], -x["confidence"], x["dma_id"]))
            for n, it in enumerate(items, 1):
                it["rank"] = n
            assign_crews(session, items, as_of)
        except Exception:
            log.exception("fusion_failed", extra={"event": "fusion_failed"})
            items = fallback_queue(session, as_of, "fusion error", wos_by_dma, dmas)
            meta["fallback"] = True

    for it in items:
        it["alert_bn"] = build_alert_bn(it)
    for it in items:
        FUSION_DECISIONS.labels(next_step=it["next_step"], review_required=str(it["review_required"]).lower()).inc()
        if it["data_freshness"]["pressure_delay_min"] is not None:
            PRESSURE_FEED_DELAY.labels(dma_id=it["dma_id"]).set(it["data_freshness"]["pressure_delay_min"])
        log.info("fusion_decision", extra={
            "event": "fusion_decision", "dma_id": it["dma_id"], "rank": it["rank"], "priority": it["priority_score"],
            "confidence": it["confidence"], "review_required": it["review_required"], "next_step": it["next_step"],
            "pattern": it["pattern"], "conflicts": len(it["conflicts"]), "fallback": it["fallback"],
            "policy_version": it["policy_version"]})
    QUEUE_REVIEW_REQUIRED.set(sum(it["review_required"] for it in items))
    FALLBACK_ACTIVE.set(1 if meta["fallback"] else 0)
    return [_order(it) for it in items], meta


_last_good: dict = {}


def _snapshot_queue() -> list[dict]:
    """DB fault: serve the last good queue, clearly marked, never more certain than before."""
    if not _last_good:
        raise RuntimeError("database unavailable and no cached snapshot yet")
    items = copy.deepcopy(_last_good["items"])
    for it in items:
        it["caveats"].insert(0, f"DATABASE UNAVAILABLE: read-only cached snapshot built {_last_good['built_at']}")
        it["review_required"] = True
        it["human_decisions"].insert(0, "Data store degraded: confirm with field/SCADA before acting")
        it["alert_bn"]["text"] = ("সতর্কতা: ডেটাবেস অনুপলব্ধ, এটি আগের সংরক্ষিত তালিকা; পদক্ষেপের আগে মাঠ বা SCADA থেকে "
                                  "নিশ্চিত হোন। " + it["alert_bn"]["text"])
    QUEUE_CACHE.labels(result="snapshot").inc()
    return items


_FINGERPRINT_SQL = text(
    "SELECT (SELECT COUNT(*) FROM scenario_run), (SELECT IFNULL(MAX(id), 0) FROM scenario_run), "
    "(SELECT IFNULL(MAX(applied_at), '') FROM scenario_run), (SELECT COUNT(*) FROM dma_metric), "
    "(SELECT COUNT(*) FROM citizen_report)")


def _db_fingerprint(session: Session | None) -> tuple | None:
    """Cheap summary of the ranking inputs stored in the database.

    state.version() only sees writes made inside this process. The CLI (`python -m app.cli replay B`,
    e.g. via `docker compose exec api ...`) writes from another process, so the cache key also carries
    this fingerprint: every replay adds a scenario_run row, reset/holdout change the row counts.
    """
    own = session is None
    s = session or SessionLocal()
    try:
        return tuple(s.execute(_FINGERPRINT_SQL).one())
    except Exception:  # noqa: BLE001 - tables missing during startup: fall back to the process version
        return None
    finally:
        if own:
            s.close()


def build_queue(session: Session | None = None, *, use_cache: bool = True) -> list[dict]:
    """Return the ranked queue exactly in the /api/queue contract shape (list of dicts)."""
    if FAULTS.get("db"):
        return _snapshot_queue()
    key = (state.version(), _db_fingerprint(session), json.dumps(FAULTS, sort_keys=True))
    if use_cache:
        with _cache_lock:
            hit = _cache.get(key)
        if hit is not None:
            QUEUE_CACHE.labels(result="hit").inc()
            return copy.deepcopy(hit)
    # single-flight: only one thread rebuilds; concurrent callers wait and then reuse the result
    with _build_lock:
        if use_cache:
            with _cache_lock:
                hit = _cache.get(key)
            if hit is not None:
                QUEUE_CACHE.labels(result="hit").inc()
                return copy.deepcopy(hit)
        QUEUE_CACHE.labels(result="miss").inc()
        own = session is None
        session = session or SessionLocal()
        try:
            with QUEUE_BUILD_LATENCY.time():
                items, meta = _build(session)
        finally:
            if own:
                session.close()
    with _cache_lock:
        _cache.clear()
        _cache[key] = items
        _last_meta.clear()
        _last_meta.update(meta)
        if not meta["fallback"] and not any(FAULTS.values()):
            _last_good.update(items=items, built_at=now_utc())
    return copy.deepcopy(items)


def last_build_meta() -> dict:
    return dict(_last_meta)
