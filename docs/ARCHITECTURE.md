# Architecture: ingest → roles → fusion → app → monitoring

```mermaid
flowchart LR
    subgraph DP["Data_Pack (synthetic)"]
        S["samples/*.csv, geojson"]
        SC["scenarios A–E"]
        G["data/generated/<br/>history (labelled)"]
    end

    subgraph API["API container: FastAPI, one worker"]
        direction LR
        ING["Ingest + validation<br/>app/ingest<br/>JSON-schema checks,<br/>quirks, PII redaction"]
        REJ[("ingest_rejection")]
        DB[("SQLite /data/nrw.db<br/>DMAs, metrics, reports,<br/>WOs, pressure, crews")]
        subgraph ROLES["Intelligence roles: app/roles"]
            T["1 Temporal / NRW anomaly<br/>median/MAD, CUSUM,<br/>rules + decision tree"]
            H["2 Hydraulic / stress<br/>pressure × recency,<br/>WO age, feed freshness"]
            R["3 Citizen reports NLP<br/>BN/EN/Banglish, gazetteer,<br/>TF-IDF dedup, incidents"]
            I["4 Impact ranker<br/>loss band, critical sites,<br/>population, SLA"]
        end
        F["Fusion policy F1–F7<br/>+ ranker + crew limits<br/>+ fallback ranker<br/>app/fusion"]
        Q["Queue cache<br/>(rebuilt on data/fault change)"]
        CASES["Cases + audit<br/>app/cases<br/>state machine, review guard"]
        OPS["/health /ready /version<br/>/metrics /api/admin/faults"]
    end

    UI["Operator UI: Streamlit<br/>Queue · DMA detail · Map ·<br/>Cases · System"]
    PROM["Prometheus"] --> GRAF["Grafana"]
    LOGS["JSON logs (stdout)<br/>fusion_decision, ingest_rejected,<br/>scenario_replayed, audit_event"]

    S --> ING
    SC -->|"CLI / POST replay"| ING
    G --> ING
    ING --> DB
    ING -->|invalid rows| REJ
    DB --> T & H & R & I
    T & H & R & I --> F
    F --> Q
    Q -->|"/api/queue, /api/status,<br/>/api/dma/{id}"| UI
    UI -->|"case actions (human)"| CASES
    CASES --> DB
    F -.->|"WO closed (Scenario E)"| CASES
    OPS --> PROM
    API --> LOGS
```

## Data flow

1. **Ingest** (`app/ingest`): CSV/JSON rows are validated against `Data_Pack/schemas` (plus DMA-ID and
   timestamp checks). Bad rows go to `ingest_rejection` with reasons and are logged; good rows are stored.
   Generated history is stored with `source=generated`; original sample rows are unchanged.
2. **Roles** (`app/roles`): four independent modules, each returns a score, a status
   (`ok/degraded/down/no_data`), evidence and caveats per DMA.
3. **Fusion** (`app/fusion/policy.py`): one policy layer combines the roles, resolves conflicts (rules F1–F7),
   emits `confidence`, `review_required`, `next_step`, alternatives and what humans decide. The ranker
   orders by `priority_score` and suggests crews within capacity. If fusion is unavailable, a rule-only
   fallback ranker runs and every item needs review.
4. **API**: the ranked queue is cached and rebuilt only when data or faults change (`app/core/state.py`).
5. **Operator UI**: reads the queue, status banners and DMA detail; the only writes are human case
   actions and operator-triggered replays.
6. **Cases** (`app/cases`): owner, sent-to, status, state machine, review guard, full audit; a closed
   work order (Scenario E) moves its case to `resolved` for a coordinator to close.
7. **Monitoring**: `/metrics` (HTTP + `nrw_*` metrics for ingest, roles, fusion, cache, cases, faults),
   JSON logs on stdout, `/health` (liveness) and `/ready` (data and model loaded).

## Components and owners

| Component | Path | Owner |
|---|---|---|
| Ingest, roles, fusion, scenarios, intelligence API, CLI | `app/ingest`, `app/roles`, `app/fusion`, `app/scenarios`, `app/api/intel.py`, `app/cli.py` | Person A |
| App shell, DB, ops endpoints, faults, metrics, logging | `app/main.py`, `app/db.py`, `app/api/health.py`, `app/api/admin.py`, `app/core/` | Person B |
| Cases and audit | `app/cases/`, `app/api/cases.py` | Person B |
| Operator UI | `ui/` | Person B |
| Deploy, monitoring, load test | `docker/`, `docker-compose.yml`, `monitoring/`, `loadtest/` | Person B |

## Resilience behaviour

| Condition | Behaviour | How to demo |
|---|---|---|
| Stale / offline pressure feed | Per-DMA degraded mode: confidence capped (0.45 stale, 0.30 offline), rank frozen on last-known data with its timestamp, review required, banner per DMA | System → Replay C |
| One role down | Remaining roles fused, factor shown as n/a, confidence ≤ 0.60, banner "X role DOWN: fused 3/4" | System → `reports DOWN` |
| Fusion / model unavailable | Fallback ranker, every item `fallback` and review required, red banner | System → `fusion DOWN` |
| Database unavailable | Last good queue served read-only, banner, case actions disabled | System → `db DOWN` |
| API unreachable | UI keeps the last snapshot per page with a red read-only banner | Stop the API |
| Invalid ingest | Rows rejected with reasons, logged, visible in the UI | System → Run invalid-ingest test |
| Low confidence | Assign refused by the API unless a human confirms review; nothing auto-dispatched | Cases → assign without the checkbox |

## Deployment

`docker compose up --build` builds two images (API with the model trained at build time; UI), stores the
database in the `nrw_data` volume and starts the UI only when `/ready` returns 200.
`docker compose --profile monitoring up --build` adds Prometheus (`:9090`) and Grafana (`:3000`).
