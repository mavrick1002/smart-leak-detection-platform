import csv
import json

from app import models as M
from app.config import SAMPLES
from app.ingest.loader import run_invalid_ingest_test
from app.ingest.validators import validate_row


def test_invalid_ingest_all_rejected_with_reasons(db):
    res = run_invalid_ingest_test(db)
    assert res == {"file": "invalid_ingest.csv", "rows": 6, "accepted": 0, "rejected": 6}
    reasons = {r.row_number: " ".join(json.loads(r.reasons)) for r in db.query(M.RejectedRow).all()}
    assert "minimum of 0" in reasons[1]                     # negative consumption
    assert "timestamp" in reasons[2]                        # not-a-timestamp
    assert "not found in dma_master" in reasons[3]          # DMA-XXX-999
    assert "unknown_flag" in reasons[4]                     # flag outside enum
    assert "not a valid number" in reasons[5]               # 'abc'
    assert "required field is empty" in reasons[6]          # empty dma_id


def test_baseline_counts_and_quirks(db):
    assert db.query(M.Dma).count() == 8
    assert db.query(M.Metric).filter_by(source="sample").count() == 17
    assert db.query(M.Metric).filter_by(source="generated").count() == 8 * 28
    assert db.query(M.WorkOrder).filter_by(wo_id="WO-9100").one().assignee_role is None   # literal "null"
    assert db.query(M.Dma).filter(M.Dma.boundary_geojson.isnot(None)).count() == 2
    assert db.query(M.RejectedRow).count() == 0


def test_real_rows_unchanged(db):
    with open(SAMPLES / "dma_metrics.csv", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            m = db.query(M.Metric).filter_by(dma_id=r["dma_id"], ts=r["ts"], source="sample").one()
            assert m.metered_consumption_kl == float(r["metered_consumption_kl"])
            assert m.night_flow_kl_h == float(r["night_flow_kl_h"])
            assert m.inflow_kl == float(r["inflow_kl"])


def test_generated_rows_labelled_and_before_real_data(db):
    gen = db.query(M.Metric).filter_by(source="generated").all()
    assert all(g.ground_truth_tag.startswith("generated_") for g in gen)
    first_real = {}
    for m in db.query(M.Metric).filter_by(source="sample").all():
        first_real[m.dma_id] = min(first_real.get(m.dma_id, m.ts), m.ts)
    assert all(g.ts < first_real[g.dma_id] for g in gen)


def test_pipe_flags_split_into_array():
    typed, errs = validate_row("dma_metrics", {"dma_id": "DMA-GUL-014", "ts": "2025-12-02T00:00:00Z",
                                               "metered_consumption_kl": "700", "night_flow_kl_h": "18",
                                               "inflow_kl": "740", "data_quality_flags": "stale|estimated",
                                               "ground_truth_tag": ""}, {"DMA-GUL-014"})
    assert not errs and typed["data_quality_flags"] == ["stale", "estimated"]
