"""Ingest: CSV/JSON -> validation -> SQLite, with every rejection logged (table + structured log)."""
from __future__ import annotations

import csv
import json
import logging
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import models as M
from app.config import GENERATED_DIR, HISTORY_DAYS, HISTORY_SEED, SAMPLES
from app.core import state
from app.core.metrics import INGEST_ROWS
from app.ingest.generator import generate_history
from app.ingest.pii import redact_row
from app.ingest.validators import validate_row
from app.timeutil import now_utc

log = logging.getLogger("nrw.ingest")

GENERATED_HISTORY_CSV = GENERATED_DIR / "dma_metrics_history.csv"
METRIC_FIELDS = ["dma_id", "ts", "metered_consumption_kl", "night_flow_kl_h", "inflow_kl",
                 "data_quality_flags", "ground_truth_tag"]


# ------------------------------------------------------------------------------------------
def read_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def known_dmas(session: Session) -> set[str]:
    return set(session.scalars(select(M.Dma.dma_id)).all())


def log_rejection(session: Session, source_file: str, entity: str, row_number: int,
                  raw: dict, reasons: list[str]) -> None:
    clean_raw = redact_row({k: v for k, v in raw.items() if k is not None})
    session.add(M.RejectedRow(source_file=source_file, entity=entity, row_number=row_number,
                              reasons=json.dumps(reasons, ensure_ascii=False),
                              raw=json.dumps(clean_raw, ensure_ascii=False), rejected_at=now_utc()))
    INGEST_ROWS.labels(entity=entity, source=source_file, result="rejected").inc()
    # never log report text / raw values: ids + reasons only
    log.warning("ingest_rejected", extra={"event": "ingest_rejected", "entity": entity,
                                          "source_file": source_file, "row_number": row_number,
                                          "reasons": reasons})


def validate_rows(session: Session, entity: str, rows: list[dict], source_file: str,
                  dmas: set[str] | None) -> list[dict]:
    good: list[dict] = []
    for i, raw in enumerate(rows, start=1):
        typed, reasons = validate_row(entity, raw, dmas)
        if reasons:
            log_rejection(session, source_file, entity, i, raw, reasons)
        else:
            good.append(typed)
            INGEST_ROWS.labels(entity=entity, source=source_file, result="accepted").inc()
    return good


# ------------------------------------------------------------------------------------------
def _metric_obj(r: dict, source: str) -> M.Metric:
    return M.Metric(dma_id=r["dma_id"], ts=r["ts"], metered_consumption_kl=r["metered_consumption_kl"],
                    night_flow_kl_h=r["night_flow_kl_h"], inflow_kl=r.get("inflow_kl"),
                    flags="|".join(r.get("data_quality_flags") or ["ok"]),
                    ground_truth_tag=r.get("ground_truth_tag"), source=source, ingested_at=now_utc())


def insert_metrics(session: Session, rows: list[dict], source: str, source_file: str) -> int:
    existing = {(m.dma_id, m.ts, m.source) for m in session.scalars(select(M.Metric)).all()}
    n = 0
    for i, r in enumerate(rows, start=1):
        key = (r["dma_id"], r["ts"], source)
        if key in existing:
            log_rejection(session, source_file, "dma_metrics", i, r, ["duplicate (dma_id, ts) for this source"])
            continue
        existing.add(key)
        session.add(_metric_obj(r, source))
        n += 1
    return n


def ingest_metrics_file(session: Session, path: Path, source: str) -> tuple[int, int]:
    rows = read_csv(path)
    before = session.query(M.RejectedRow).count()
    good = validate_rows(session, "dma_metrics", rows, path.name, known_dmas(session))
    n = insert_metrics(session, good, source, path.name)
    session.flush()
    return n, session.query(M.RejectedRow).count() - before


def ingest_reports(session: Session, rows: list[dict], source_file: str, source: str) -> tuple[int, int]:
    good = validate_rows(session, "citizen_reports", rows, source_file, known_dmas(session))
    rejected = len(rows) - len(good)
    n = 0
    for r in good:
        if session.get(M.Report, r["report_id"]) is not None:
            log_rejection(session, source_file, "citizen_reports", 0, r, ["duplicate report_id"])
            rejected += 1
            continue
        session.add(M.Report(report_id=r["report_id"], ts=r["ts"], channel=r["channel"], text=r["text"],
                             language=r["language"], landmark=r.get("landmark"), dma_id_hint=r.get("dma_id_hint"),
                             lat=r.get("lat"), lon=r.get("lon"), duplicate_of=r.get("duplicate_of"), source=source))
        n += 1
    return n, rejected


# ------------------------------------------------------------------------------------------
def _load_simple(session: Session, entity: str, filename: str, model, mapper) -> int:
    rows = read_csv(SAMPLES / filename)
    dmas = None if entity == "dma_master" else known_dmas(session)
    good = validate_rows(session, entity, rows, filename, dmas)
    for r in good:
        session.add(model(**mapper(r)))
    session.flush()
    return len(good)


def ensure_generated_history(session: Session, regenerate: bool = False) -> Path:
    """Write data/generated/dma_metrics_history.csv from the earliest real row of each DMA."""
    if GENERATED_HISTORY_CSV.exists() and not regenerate:
        return GENERATED_HISTORY_CSV
    anchors: dict[str, dict] = {}
    for r in read_csv(SAMPLES / "dma_metrics.csv"):
        if r["dma_id"] and (r["dma_id"] not in anchors or r["ts"] < anchors[r["dma_id"]]["ts"]):
            anchors[r["dma_id"]] = r
    rows = generate_history(anchors, days=HISTORY_DAYS, seed=HISTORY_SEED)
    GENERATED_HISTORY_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(GENERATED_HISTORY_CSV, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=METRIC_FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({**r, "data_quality_flags": "|".join(r["data_quality_flags"])})
    return GENERATED_HISTORY_CSV


def clear_all(session: Session) -> None:
    for model in (M.Metric, M.FlagOverlay, M.Report, M.WorkOrder, M.PressureEvent, M.FeedStatus,
                  M.CriticalSite, M.Crew, M.Landmark, M.RejectedRow, M.ScenarioRun, M.AppState, M.Dma):
        session.execute(delete(model))
    session.flush()


def load_baseline(session: Session) -> dict:
    """Load every baseline file in samples/ plus the labelled generated history."""
    counts: dict[str, int] = {}
    counts["dma_master"] = _load_simple(session, "dma_master", "dma_master.csv", M.Dma, lambda r: dict(
        dma_id=r["dma_id"], name=r["name"], zone_code=r["zone_code"], centroid_lat=r["centroid_lat"],
        centroid_lon=r["centroid_lon"], population_est=r.get("population_est"),
        pipe_km_est=r.get("pipe_km_est"), parent_dma_id=r.get("parent_dma_id")))
    # boundaries (2 of 8 DMAs)
    gj_path = SAMPLES / "dma_boundaries.geojson"
    if gj_path.exists():
        gj = json.loads(gj_path.read_text(encoding="utf-8"))
        for f in gj.get("features", []):
            d = session.get(M.Dma, f.get("properties", {}).get("dma_id"))
            if d is not None:
                d.boundary_geojson = json.dumps(f["geometry"])
        counts["dma_boundaries"] = len(gj.get("features", []))
    counts["landmark_gazetteer"] = _load_simple(session, "landmark_gazetteer", "landmark_gazetteer.csv", M.Landmark,
                                                lambda r: {k: r[k] for k in ("landmark_id", "landmark", "aliases", "dma_id", "lat", "lon")})
    counts["critical_sites"] = _load_simple(session, "critical_sites", "critical_sites.csv", M.CriticalSite,
                                            lambda r: {k: r[k] for k in ("site_id", "name", "site_type", "dma_id", "lat", "lon")})
    counts["crews"] = _load_simple(session, "crews", "crews.csv", M.Crew, lambda r: dict(
        crew_id=r["crew_id"], crew_name=r["crew_name"], crew_type=r["crew_type"], assignee_role=r.get("assignee_role"),
        shift=r["shift"], shift_start=r["shift_start"], shift_end=r["shift_end"], status=r["status"],
        base_zone_code=r.get("base_zone_code"), max_jobs_per_shift=r.get("max_jobs_per_shift") or 1))
    counts["work_orders"] = _load_simple(session, "work_orders", "work_orders.csv", M.WorkOrder, lambda r: dict(
        wo_id=r["wo_id"], dma_id=r["dma_id"], opened_at=r["opened_at"], type=r["type"], status=r["status"],
        priority_hint=r.get("priority_hint"), sla_hours_remaining=r.get("sla_hours_remaining"),
        assignee_role=r.get("assignee_role"), closed_at=r.get("closed_at"),
        resolution_code=r.get("resolution_code"), notes=r.get("notes")))
    counts["pressure_events"] = _load_simple(session, "pressure_events", "pressure_events.csv", M.PressureEvent, lambda r: dict(
        event_id=r["event_id"], dma_id=r["dma_id"], ts_start=r["ts_start"], ts_end=r.get("ts_end"),
        severity=r["severity"], pressure_kpa=r["pressure_kpa"], sensor_id=r.get("sensor_id"),
        feed_status=r.get("feed_status")))
    counts["citizen_reports"], _ = ingest_reports(session, read_csv(SAMPLES / "citizen_reports.csv"),
                                                  "citizen_reports.csv", "sample")
    counts["dma_metrics"], _ = ingest_metrics_file(session, SAMPLES / "dma_metrics.csv", "sample")
    hist = ensure_generated_history(session)
    counts["generated_history"], _ = ingest_metrics_file(session, hist, "generated")
    session.flush()
    state.bump("baseline")
    log.info("baseline_loaded", extra={"event": "baseline_loaded", "counts": counts})
    return counts


def run_invalid_ingest_test(session: Session) -> dict:
    """Ingest samples/invalid_ingest.csv; every row is expected to be rejected and logged."""
    path = SAMPLES / "invalid_ingest.csv"
    accepted, rejected = ingest_metrics_file(session, path, "invalid_test")
    return {"file": path.name, "rows": len(read_csv(path)), "accepted": accepted, "rejected": rejected}


def apply_holdout(session: Session) -> list[dict]:
    """Apply samples/holdout_injection.csv as complete metric rows (documented fill rule):
    consumption = last known consumption; inflow = last inflow + max(0, nf - last_nf) * 24
    (a physical leak adds roughly constant flow through the day); flags = ok."""
    rows = read_csv(SAMPLES / "holdout_injection.csv")
    built = []
    for r in rows:
        last = session.scalars(select(M.Metric).where(M.Metric.dma_id == r["dma_id"],
                                                      M.Metric.source.in_(["sample", "generated"]))
                               .order_by(M.Metric.ts.desc())).first()
        if last is None:
            continue
        nf = float(r["night_flow_kl_h"])
        built.append({"dma_id": r["dma_id"], "ts": r["ts"], "metered_consumption_kl": str(last.metered_consumption_kl),
                      "night_flow_kl_h": str(nf),
                      "inflow_kl": str(round((last.inflow_kl or 0) + max(0.0, nf - last.night_flow_kl_h) * 24, 1)),
                      "data_quality_flags": "ok", "ground_truth_tag": r["ground_truth_tag"]})
    good = validate_rows(session, "dma_metrics", built, "holdout_injection.csv", known_dmas(session))
    insert_metrics(session, good, "holdout", "holdout_injection.csv")
    session.flush()
    state.bump("holdout")
    return good
