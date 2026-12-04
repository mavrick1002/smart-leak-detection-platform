# Integration contract between Person A and Person B

## 1. What Person B must provide (Person A's code imports these)

Person A wrote **stubs** for these files so the backend runs on its own. Person B may replace them
completely, but must **keep these names and signatures**:

| File | Must export | Used by A for |
|---|---|---|
| `app/db.py` | `Base` (SQLAlchemy 2.0 `DeclarativeBase`), `engine`, `SessionLocal`, `session_scope()` (context manager: commit/rollback), `init_db()` | All of A's tables are declared on `Base` (`app/models.py`). `init_db()` must import **every module that declares tables** (`app.models`, `app.cases.service` / `app.cases.models`) before `create_all`. Otherwise the CLI fails with `no such table: audit_log`. |
| `app/core/faults.py` | `FAULTS: dict[str,bool]` with keys `temporal, hydraulic, reports, impact, fusion, db`; `set_fault(name, down)` that **calls `app.core.state.bump()`** | Role skip / fallback ranker / DB snapshot; bump() invalidates the queue cache |
| `app/core/metrics.py` | `INGEST_ROWS`, `ROLE_RUNS`, `ROLE_LATENCY`, `QUEUE_BUILD_LATENCY`, `QUEUE_CACHE`, `FUSION_DECISIONS`, `QUEUE_REVIEW_REQUIRED`, `FALLBACK_ACTIVE`, `PRESSURE_FEED_DELAY`, `SCENARIO_REPLAYS` (same names and labels as the stub) | Observability of ingest / roles / fusion |
| `app/cases/service.py` | `record_audit(session, *, entity_type, entity_id, action, actor, from_status=None, to_status=None, note=None, details=None, case_id=None, ts=None) -> int` and `reset_cases(session)` | Scenario E work-order closure, scenario replay audit, `/api/reset` |
| `app/main.py` | `app.include_router(intel.router)` and, at startup, `ensure_loaded()` from `app.bootstrap` | Mounts A's endpoints and loads data |
| `app/core/logging_setup.py` | JSON logger that prints `extra={...}` fields | A logs `event=fusion_decision`, `ingest_rejected`, `scenario_replayed`, `role_failed` |

Scenario E: A calls `record_audit(entity_type="work_order", entity_id="WO-8831", action="work_order_update",
from_status="open", to_status="closed", details={closed_at, resolution_code, owner_preserved, dma_id})`.
If B keeps a case per DMA, B's `record_audit` (or a listener) can also move the open case for that
DMA to `resolved` and write its own audit row.

## 2. What Person A provides

| Path | What |
|---|---|
| `app/fusion/ranker.py` → `build_queue()` | Returns `list[dict]` exactly matching `docs/schemas/queue.schema.json` |
| `app/api/intel.py` → `router` | Endpoints listed in `docs/api_contract.md` |
| `app/bootstrap.py` | `ensure_loaded()` (startup), `reset_all()` |
| `app/cli.py` | `python -m app.cli load / reset / replay B / queue / invalid-test / holdout / status` |
| `app/models.py`, `app/ingest/`, `app/roles/`, `app/fusion/`, `app/scenarios/` | Ingest, the 4 intelligence roles, fusion, scenarios |
| `data/generated/dma_metrics_history.csv` | Labelled generated history (commit this file) |
| `mock/*.json`, `docs/schemas/*.json`, `docs/api_contract.md` | UI development without the backend |
| `tests/` | `pytest -q` (72 tests) |
| `docs/DATA_NOTE.md`, `docs/INTELLIGENCE_AND_FUSION.md`, `docs/VALIDATION.md`, `docs/VALIDATION_RESULTS.md` | Required documentation |

## 2b. Contract changes in fusion-v1.1 (additive only: nothing renamed or removed)

| Where | New field / endpoint | UI suggestion |
|---|---|---|
| queue item | `rules_fired: string[]` (`F1`…`F6`, `FALLBACK`) | Small chips next to the headline |
| queue item | `ledger: {temporal, hydraulic, reports, corroboration, rule_adjustment, suspicion, impact_multiplier, priority_score}` or null | "Why this rank" stacked bar |
| `signals` | `reports_incidents_24h` | "10 reports → 6 copies → 3 incidents" |
| queue item | `alert_bn: {text, cites[]}` | Ready-made Bangla alert. Show `text` as is; no need to build it in the UI |
| `rules_fired` | new value `F7` (baseline mostly generated → confidence at most medium) | Chip "generated baseline" |
| `data_freshness` | `rank_frozen_at` (string or null) | "Rank frozen since 14:32 (feed stale)" |
| `/api/dma/{id}` | `baseline.frozen_since`, `reports[].incident_id` | Mark the frozen baseline on the chart; group reports by incident |
| endpoints | `GET /api/queue?limit=N`, `GET /ready` | Top-N widget; compose healthcheck |

`policy_version` is now `fusion-v1.1`. Re-copy `mock/` and `docs/schemas/` from the new handoff zip.

## 3. Folder ownership (avoids merge conflicts)

- **A:** `app/ingest/`, `app/roles/`, `app/fusion/`, `app/scenarios/`, `app/api/intel.py`, `app/models.py`,
  `app/config.py`, `app/timeutil.py`, `app/bootstrap.py`, `app/cli.py`, `app/core/state.py`, `scripts/`, `tests/`,
  `data/generated/`, `mock/`, `docs/schemas/`, `docs/api_contract.md`, `docs/DATA_NOTE.md`, `docs/VALIDATION*.md`,
  `docs/INTELLIGENCE_AND_FUSION.md`
- **B:** `app/main.py`, `app/db.py`, `app/core/faults.py`, `app/core/metrics.py`, `app/core/logging_setup.py`,
  `app/cases/`, `app/explain/`, `ui/`, `loadtest/`, `Dockerfile*`, `docker-compose.yml`, `README.md`,
  `docs/ARCHITECTURE.md`, `docs/RESPONSIBLE_DESIGN.md`

## 4. Docker notes for Person B

- Base image `python:3.12-slim`; `pip install --no-cache-dir -r requirements.txt` (all wheels exist; no compiler needed).
- In the API Dockerfile, run `RUN python -m app.cli train` after copying the code. The decision tree
  is then pickled with the same scikit-learn version that loads it. `models/*.joblib` is git-ignored.
- Env: `DATABASE_URL=sqlite:////data/nrw.db` (mount a volume at `/data`), optional `NRW_AS_OF`, `LOG_LEVEL`.
- Health check: `GET /health` (liveness). Readiness: `GET /ready` returns 200 once data and the model are loaded,
  503 before that. Use it as the compose `healthcheck` and for `depends_on: condition: service_healthy`.
- Command: `uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1`. Use one worker with
  SQLite: fault toggles and the cache live in process memory.
- `Data_Pack/` must be inside the image (or mounted) at `/app/Data_Pack`, or set `NRW_DATA_PACK`.
