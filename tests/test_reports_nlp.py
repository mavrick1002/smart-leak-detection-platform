from app import models as M
from app.config import SCENARIOS
from app.ingest.loader import ingest_reports, read_csv
from app.roles import reports as R


def test_normalize_bangla_variants_and_digits():
    assert R.normalize("বেড়িবাঁধ") == R.normalize("বেড়িবাধ")
    assert R.normalize("ধানমন্ডি ২৭-এ") == R.normalize("ধানমন্ডি 27 এ")


def test_language_detector_corrects_labels():
    assert R.detect_language("Mirpur 10 e shower e pani kom") == "banglish"   # labelled 'en' in the pack
    assert R.detect_language("বেড়িবাধে পানি আসে না পুরো রাত") == "bn"         # labelled 'mixed'
    assert R.detect_language("Low pressure near Beribadh WASA line") == "en"


def test_intent_lexicon():
    assert R.classify_intent(R.normalize("চাপ একদম কম"))[0] == "low_pressure"
    assert R.classify_intent(R.normalize("ধানমন্ডি ২৭ জলাবদ্ধতা না পানি নেই")) == ("no_water", True)
    assert R.classify_intent(R.normalize("help dhanmondi water"))[0] == "vague"


def test_mirpur_alone_is_not_guessed(db):
    db.add(M.Report(report_id="T-1", ts="2025-12-01T17:00:00Z", channel="social", text="Mirpur e pani nai",
                    language="en", landmark=None, dma_id_hint=None, lat=None, lon=None, duplicate_of=None, source="test"))
    db.flush()
    row = next(r for r in R.analyze(db, "2025-12-01T18:00:00Z") if r["report_id"] == "T-1")
    assert row["needs_review"] is True
    assert row["dma_id"] is None or row["mapping_method"] in ("fuzzy", "ambiguous", "text_alias")


def test_text_alias_mapping_without_hint(db):
    db.add(M.Report(report_id="T-2", ts="2025-12-01T17:00:00Z", channel="app", text="জনসন রোডে পানি নেই",
                    language="bn", landmark=None, dma_id_hint=None, lat=None, lon=None, duplicate_of=None, source="test"))
    db.flush()
    row = next(r for r in R.analyze(db, "2025-12-01T18:00:00Z") if r["report_id"] == "T-2")
    assert row["dma_id"] == "DMA-BRD-005" and row["mapping_method"] == "text_alias"


def test_scenario_b_dedup(db):
    ingest_reports(db, read_csv(SCENARIOS / "scenario_b_report_flood" / "citizen_reports_burst.csv"), "b", "scenario_B")
    rows = [r for r in R.analyze(db, "2025-12-01T18:00:00Z") if r["report_id"].startswith("RPT-B")]
    clusters = {r["cluster_id"] for r in rows}
    assert len(rows) == 10 and len(clusters) == 6
    copies = [r["report_id"] for r in rows if r["cluster_id"] == "RPT-B-0001"]
    assert set(copies) == {"RPT-B-0001", "RPT-B-0002", "RPT-B-0003", "RPT-B-0008", "RPT-B-0010"}
    assert all(r["dma_id"] == "DMA-DHN-003" for r in rows)   # incl. the 3 without dma_id_hint
