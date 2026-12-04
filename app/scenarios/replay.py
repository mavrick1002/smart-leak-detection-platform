"""Scenario A-E replay (CLI: python -m app.cli replay B ; API: POST /api/scenarios/{id}/replay).

Every replay validates its files with the same schema validators as baseline ingest, records a
scenario_run row, writes an audit event, bumps the data version (queue refresh) and returns the
new top of the queue.
"""
from __future__ import annotations

import json
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as M
from app.cases.service import record_audit
from app.config import SCENARIOS
from app.core import state
from app.core.metrics import SCENARIO_REPLAYS
from app.ingest.loader import ingest_metrics_file, ingest_reports, known_dmas, log_rejection, read_csv
from app.ingest.validators import validate_row
from app.timeutil import now_utc

log = logging.getLogger("nrw.scenario")

CATALOG = {
    "A": {"name": "Billing-cycle consumption spike", "folder": "scenario_a_billing_spike",
          "files": ["dma_metrics_overlay.csv"],
          "expected": "DMA-JTR-002 classified as billing artifact (not leak); confidence capped; desk review"},
    "B": {"name": "Report flood, stable DMA metrics", "folder": "scenario_b_report_flood",
          "files": ["citizen_reports_burst.csv", "dma_metrics_overlay.csv"],
          "expected": "DMA-DHN-003 report-driven suspicion, dedup 10->6, verification-first, review_required"},
    "C": {"name": "Stale / delayed pressure ingest", "folder": "scenario_c_stale_pressure",
          "files": ["pressure_feed_status.json"],
          "expected": "GUL-014 stale and MDP-007 offline: degraded mode, timestamps kept, confidence lowered"},
    "D": {"name": "Heat demand + real leak", "folder": "scenario_d_combined_stress",
          "files": ["dma_metrics_overlay.csv"],
          "expected": "DMA-MDP-007 multi-cause narrative: leak + demand surge"},
    "E": {"name": "Work order closed, metrics normalise", "folder": "scenario_e_case_closure",
          "files": ["work_order_update.json", "dma_metrics_normalize.csv"],
          "expected": "WO-8831 closed in audit (owner kept); GUL-014 drops in rank"},
}


def _get_state(session: Session, key: str, default):
    row = session.get(M.AppState, key)
    return json.loads(row.value) if row else default


def _set_state(session: Session, key: str, value) -> None:
    row = session.get(M.AppState, key)
    if row is None:
        session.add(M.AppState(key=key, value=json.dumps(value)))
    else:
        row.value = json.dumps(value)


def active_scenarios(session: Session) -> list[str]:
    return _get_state(session, "active_scenarios", [])


def global_ingest_status(session: Session) -> str:
    return _get_state(session, "global_ingest_status", "ok")


def catalog(session: Session) -> list[dict]:
    active = set(active_scenarios(session))
    return [{"id": k, "name": v["name"], "files": [f"scenarios/{v['folder']}/{f}" for f in v["files"]],
             "expected": v["expected"], "applied": k in active} for k, v in CATALOG.items()]


# ------------------------------------------------------------------------------------------
def _replay_metrics(session: Session, folder, fname: str, sid: str) -> tuple[int, int]:
    return ingest_metrics_file(session, folder / fname, f"scenario_{sid}")


def _replay_c(session: Session, folder) -> tuple[dict, int, list[str]]:
    payload = json.loads((folder / "pressure_feed_status.json").read_text(encoding="utf-8"))
    payload_no_note = {k: v for k, v in payload.items() if k != "_note"}
    typed, reasons = validate_row("pressure_feed_status", payload_no_note)
    if reasons:
        log_rejection(session, "pressure_feed_status.json", "pressure_feed_status", 1, {"payload": "omitted"}, reasons)
        return {}, 1, ["file rejected"]
    dmas = known_dmas(session)
    notes, n_s, n_o, rejected = [], 0, 0, 0
    for i, s in enumerate(payload["sensors"], 1):
        if s["dma_id"] not in dmas:
            log_rejection(session, "pressure_feed_status.json", "pressure_feed_status", i, s, [f"dma_id {s['dma_id']!r} not in dma_master"])
            rejected += 1
            continue
        row = session.get(M.FeedStatus, s["sensor_id"])
        if row is None:
            session.add(M.FeedStatus(sensor_id=s["sensor_id"], dma_id=s["dma_id"], feed_status=s["feed_status"],
                                     last_live_at=s["last_live_at"].replace("+00:00", "Z"), source="scenario_C"))
        else:
            row.feed_status, row.last_live_at, row.source = s["feed_status"], s["last_live_at"], "scenario_C"
        n_s += 1
        notes.append(f"{s['dma_id']}: pressure feed {s['feed_status']} (last live {s['last_live_at']})")
    with_metrics = set(session.scalars(select(M.Metric.dma_id).distinct()).all())
    for j, o in enumerate(payload["dma_metric_overlay"], 1):
        if o["dma_id"] not in dmas or o["dma_id"] not in with_metrics:
            # a quality flag needs a reading to attach to; never invent one
            log_rejection(session, "pressure_feed_status.json", "dma_metric_overlay", j, o,
                          [f"dma_id {o['dma_id']!r} has no metric rows to flag"])
            rejected += 1
            continue
        session.add(M.FlagOverlay(dma_id=o["dma_id"], applies_at=o["ts"], flags="|".join(o["data_quality_flags"]),
                                  source="scenario_C"))
        n_o += 1
        notes.append(f"{o['dma_id']}: flags {o['data_quality_flags']} applied from {o['ts']}; last known readings and "
                     f"their observation timestamps retained")
    _set_state(session, "global_ingest_status", payload["global_ingest_status"])
    return {"feed_status": n_s, "flag_overlays": n_o}, rejected, notes


def _replay_e(session: Session, folder) -> tuple[dict, int, list[str]]:
    upd = json.loads((folder / "work_order_update.json").read_text(encoding="utf-8"))
    typed, reasons = validate_row("work_order_update", upd)
    if reasons:
        log_rejection(session, "work_order_update.json", "work_order_update", 1, upd, reasons)
        return {}, 1, ["work order update rejected"]
    wo = session.get(M.WorkOrder, typed["wo_id"])
    if wo is None:
        log_rejection(session, "work_order_update.json", "work_order_update", 1, upd, [f"unknown wo_id {typed['wo_id']}"])
        return {}, 1, ["unknown work order"]
    before = wo.status
    owner = wo.assignee_role                       # preserved: the update never touches ownership
    wo.status = typed["status"]
    wo.closed_at = typed.get("closed_at")
    wo.resolution_code = typed.get("resolution_code")
    wo.notes = typed.get("notes")
    record_audit(session, entity_type="work_order", entity_id=wo.wo_id, action="work_order_update",
                 actor="system:scenario_E", from_status=before, to_status=wo.status, note=wo.notes,
                 details={"closed_at": wo.closed_at, "resolution_code": wo.resolution_code, "owner_preserved": owner,
                          "dma_id": wo.dma_id}, ts=wo.closed_at or now_utc())
    n, rej = ingest_metrics_file(session, folder / "dma_metrics_normalize.csv", "scenario_E")
    notes = [f"{wo.wo_id}: {before} -> {wo.status} at {wo.closed_at} ({wo.resolution_code}); owner '{owner}' preserved",
             f"{n} normalised metric row(s) ingested as a new observation; ranking refreshed"]
    return {"work_order_updates": 1, "metrics": n}, rej, notes


def replay(session: Session, sid: str) -> dict:
    sid = sid.upper()
    if sid not in CATALOG:
        raise KeyError(f"unknown scenario {sid!r}; valid: {sorted(CATALOG)}")
    folder = SCENARIOS / CATALOG[sid]["folder"]
    ingested: dict[str, int] = {}
    rejected = 0
    notes: list[str] = []
    if sid in ("A", "D"):
        n, rej = _replay_metrics(session, folder, "dma_metrics_overlay.csv", sid)
        ingested["metrics"], rejected = n, rej
        notes.append(f"{n} overlay metric row(s) ingested")
    elif sid == "B":
        n_r, rej_r = ingest_reports(session, read_csv(folder / "citizen_reports_burst.csv"),
                                    "citizen_reports_burst.csv", "scenario_B")
        n_m, rej_m = _replay_metrics(session, folder, "dma_metrics_overlay.csv", sid)
        ingested.update(reports=n_r, metrics=n_m)
        rejected = rej_r + rej_m
        notes.append(f"{n_r} burst reports ingested; 18:00Z metric overlay treated as a same-day point check")
    elif sid == "C":
        ingested, rejected, notes = _replay_c(session, folder)
    elif sid == "E":
        ingested, rejected, notes = _replay_e(session, folder)
    active = active_scenarios(session)
    if sid not in active:
        active.append(sid)
    _set_state(session, "active_scenarios", sorted(active))
    applied_at = now_utc()
    session.add(M.ScenarioRun(scenario=sid, applied_at=applied_at,
                              summary=json.dumps({"ingested": ingested, "rejected": rejected, "notes": notes})))
    record_audit(session, entity_type="scenario", entity_id=sid, action="scenario_replay", actor="operator",
                 note=CATALOG[sid]["name"], details={"ingested": ingested, "rejected": rejected})
    session.flush()
    state.bump(f"scenario_{sid}")
    SCENARIO_REPLAYS.labels(scenario=sid).inc()
    log.info("scenario_replayed", extra={"event": "scenario_replayed", "scenario": sid, "ingested": ingested,
                                         "rejected": rejected})
    from app.fusion.ranker import build_queue
    q = build_queue(session)
    return {"scenario": sid, "applied_at": applied_at, "ingested": ingested, "rejected": rejected, "notes": notes,
            "queue_top": [{k: it[k] for k in ("rank", "dma_id", "priority_score", "confidence", "review_required",
                                               "next_step", "headline")} for it in q[:5]]}
