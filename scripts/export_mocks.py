"""Export mock JSON files for Person B from the REAL API (not hand-written), each one schema-validated.

    python -m scripts.export_mocks

Every file is produced by calling the FastAPI app in-process on a fresh in-memory DB, so the
mocks are byte-for-byte what the live backend returns for that state.
"""
from __future__ import annotations

import json
import logging
import os
import sys

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
logging.disable(logging.WARNING)

from fastapi.testclient import TestClient  # noqa: E402
from jsonschema import Draft202012Validator  # noqa: E402

from app.config import ROOT  # noqa: E402

MOCK = ROOT / "mock"
SCHEMAS = ROOT / "docs" / "schemas"


def _schema(name: str, ref: str | None = None) -> dict:
    s = json.loads((SCHEMAS / name).read_text(encoding="utf-8"))
    return {**s["$defs"][ref], "$defs": s["$defs"]} if ref else s


def _check(payload, schema: dict, label: str) -> None:
    errs = list(Draft202012Validator(schema).iter_errors(payload))
    if errs:
        raise SystemExit(f"{label}: schema errors: {[e.message for e in errs[:3]]}")


def main() -> int:
    from app.main import app
    MOCK.mkdir(exist_ok=True)
    written = []
    q_schema, st_schema = _schema("queue.schema.json"), _schema("status.schema.json")
    dma_schema, rej_schema = _schema("dma_detail.schema.json"), _schema("rejections.schema.json")
    replay_schema = _schema("scenarios.schema.json", "ReplayResult")
    sc_list_schema = {"type": "array", "items": _schema("scenarios.schema.json", "ScenarioInfo")}

    def save(name: str, payload, schema: dict) -> None:
        _check(payload, schema, name)
        (MOCK / name).write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        written.append(name)

    with TestClient(app) as c:
        def reset():
            for role in ("temporal", "hydraulic", "reports", "impact", "fusion", "db"):
                c.post("/api/admin/faults", json={"role": role, "down": False})
            c.post("/api/reset")

        # ---- baseline --------------------------------------------------------------------
        reset()
        save("mock_queue.json", c.get("/api/queue").json(), q_schema)
        save("mock_status.json", c.get("/api/status").json(), st_schema)
        save("mock_scenarios.json", c.get("/api/scenarios").json(), sc_list_schema)
        save("mock_dma_detail_DMA-GUL-014.json", c.get("/api/dma/DMA-GUL-014").json(), dma_schema)
        c.post("/api/ingest/invalid-test")
        save("mock_rejections.json", c.get("/api/ingest/rejections").json(), rej_schema)

        # ---- each scenario on a fresh baseline ---------------------------------------------
        for sid in "ABCDE":
            reset()
            r = c.post(f"/api/scenarios/{sid}/replay").json()
            if sid in "BC":
                save(f"mock_replay_{sid}.json", r, replay_schema)
            save(f"mock_queue_scenario_{sid}.json", c.get("/api/queue").json(), q_schema)
            if sid == "B":
                save("mock_dma_detail_DMA-DHN-003_scenario_B.json", c.get("/api/dma/DMA-DHN-003").json(), dma_schema)
            if sid == "C":
                save("mock_status_scenario_C.json", c.get("/api/status").json(), st_schema)

        # ---- B + C together (tie-break replay) -------------------------------------------------
        reset()
        c.post("/api/scenarios/B/replay")
        c.post("/api/scenarios/C/replay")
        save("mock_queue_scenario_BC.json", c.get("/api/queue").json(), q_schema)

        # ---- resilience ------------------------------------------------------------------
        reset()
        c.post("/api/admin/faults", json={"role": "reports", "down": True})
        save("mock_queue_role_down_reports.json", c.get("/api/queue").json(), q_schema)
        save("mock_status_role_down_reports.json", c.get("/api/status").json(), st_schema)
        c.post("/api/admin/faults", json={"role": "reports", "down": False})
        c.post("/api/admin/faults", json={"role": "fusion", "down": True})
        save("mock_queue_fallback.json", c.get("/api/queue").json(), q_schema)
        save("mock_status_fallback.json", c.get("/api/status").json(), st_schema)
        reset()

    print(f"wrote {len(written)} schema-valid files to {MOCK}:")
    for w in written:
        print("  ", w)
    return 0


if __name__ == "__main__":
    sys.exit(main())
