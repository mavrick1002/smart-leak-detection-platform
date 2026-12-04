# Mock JSON files for Person B (UI)

These files are **exported from the real API** (`python -m scripts.export_mocks`), not hand-written.
Every file is validated against `docs/schemas/*.json` before it is written. `tests/test_contract.py`
re-checks them, so the real `/api/queue` and these mocks always have the same shape.

| File | Endpoint | State |
|---|---|---|
| `mock_queue.json` | GET /api/queue | Baseline (as_of 2025-12-01T18:00Z) |
| `mock_queue_scenario_A.json` … `_E.json` | GET /api/queue | After replaying that one scenario on a fresh baseline |
| `mock_queue_scenario_BC.json` | GET /api/queue | B and C replayed together (tie-break demo) |
| `mock_queue_role_down_reports.json` | GET /api/queue | Reports role down → fused 3/4 roles |
| `mock_queue_fallback.json` | GET /api/queue | Fusion down → fallback ranker |
| `mock_status*.json` | GET /api/status | Baseline / scenario C / role down / fallback (banners!) |
| `mock_dma_detail_DMA-GUL-014.json` | GET /api/dma/DMA-GUL-014 | Detail page (32 metric rows, 28 of them `source=generated`) |
| `mock_dma_detail_DMA-DHN-003_scenario_B.json` | GET /api/dma/DMA-DHN-003 | Report flood with clusters |
| `mock_replay_B.json`, `mock_replay_C.json` | POST /api/scenarios/{id}/replay | Replay response |
| `mock_scenarios.json` | GET /api/scenarios | Scenario buttons |
| `mock_rejections.json` | GET /api/ingest/rejections | The 6 rejected rows from invalid_ingest.csv |

**fusion-v1.1 (additive):** every queue item now also has `rules_fired`, `ledger`,
`signals.reports_incidents_24h`, `data_freshness.rank_frozen_at` and a ready-made Bangla alert
`alert_bn: {text, cites}`. `rules_fired` may contain `F7` (generated baseline: confidence at most medium). See `docs/INTEGRATION_A_B.md` §2b.

Streamlit quick start without a backend:

```python
import json, os, requests
API = os.getenv("API_URL")                      # unset -> use mocks
def get(path, mock):
    if API:
        return requests.get(API + path, timeout=5).json()
    return json.load(open(f"mock/{mock}", encoding="utf-8"))
queue = get("/api/queue", "mock_queue.json")
```

Field meanings and UI rules: `docs/api_contract.md`.
