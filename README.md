# NRW Leak Prioritization Command Platform

NeuraHack 2026 Final. A decision-support platform for a water utility control room. It fuses DMA
metrics, pressure events, work orders and citizen reports (Bangla / English / Banglish) through four
intelligence roles and a fusion policy into a ranked, explainable investigation queue, with
human-owned cases, safe degraded modes and observability.

## Run with Docker (one command)

Prerequisites: Docker Desktop with Compose v2.24 or newer (for the optional `.env` file).

```bash
docker compose up --build
# with Prometheus + Grafana:
docker compose --profile monitoring up --build
```

The Data_Pack is built into the API image and loaded automatically on first start (the database lives
in the `nrw_data` volume). The UI starts once the API reports ready.

| Service | URL |
|---|---|
| Operator UI | http://localhost:8501 |
| API docs | http://localhost:8000/docs |
| Liveness / readiness | http://localhost:8000/health · http://localhost:8000/ready |
| Metrics | http://localhost:8000/metrics |
| Prometheus / Grafana | http://localhost:9090 · http://localhost:3000 (monitoring profile; user `admin`, password from `.env`, default `change-me`; dashboard "NRW Command Platform" is provisioned) |

Optional settings: copy `.env.example` to `.env`.

## Run locally (without Docker)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt
uvicorn app.main:app --port 8000      # terminal 1: loads Data_Pack on first start
streamlit run ui/main.py              # terminal 2 (from the repo root, so .streamlit/config.toml applies)
```

## Operator UI

`ui/main.py` is the entry point. Pages: **Overview** (landing page: the problem, live queue preview, how
it works, measured proof, FAQ), **Priority queue**, **DMA detail**, **Map**, **Cases**, **System**.

The visual system follows the project skill `.claude/skills/landing-page-design` (water palette, one
typeface Manrope with Noto Sans Bengali only for Bangla glyphs, Tailwind type scale through named text
styles, spacing tokens, one easing curve, scroll reveal tagline). Theme: `ui/theme.py` and
`.streamlit/config.toml`. The platform is generic for a city water utility and uses no real
organisation's name or branding.

## Load data and replay scenarios

The API loads the baseline at startup. The same actions are available from the UI (System page),
the API, or the CLI:

```bash
python -m app.cli load            # create tables + load baseline (idempotent)
python -m app.cli replay B        # or A, C, D, E; several at once: replay B C
python -m app.cli queue --top 5   # print the ranked queue
python -m app.cli invalid-test    # ingest samples/invalid_ingest.csv: all 6 rows rejected and logged
python -m app.cli holdout         # optional self-test
python -m app.cli reset           # wipe and reload the baseline (also clears cases)
```

API equivalents: `POST /api/scenarios/{A..E}/replay`, `POST /api/reset`, `POST /api/ingest/invalid-test`.

## Confirm it is healthy

- `GET /ready` returns `{"status": "ready", "dmas": 8, ...}`.
- The UI Queue page shows DMA-GUL-014 at #1 and DMA-MDP-007 at #2 on the baseline.

## Tests

```bash
pytest -q        # 111 tests: ingest, roles, fusion, scenarios, contract, guardrails, cases, cache, UI vs rulebook, design rules
```

End-to-end browser flows (two operator journeys, clicked in Edge): `scripts/e2e_browser_flows.py`
(see its header for how to run it; last run 17/17 checks passed).

## Load test

See `loadtest/RESULTS.md` (50 operators, 2 min, against the Docker deployment: 4,570 requests, 0 errors, p95 11 ms).
Deployment and observability evidence (compose status, `/metrics`, Prometheus, Grafana, UI): `docs/screenshots/`.

## Documentation

| Document | Content |
|---|---|
| `docs/ARCHITECTURE.md` | Diagram and data flow: ingest → roles → fusion → app → monitoring; resilience table |
| `docs/INTELLIGENCE_AND_FUSION.md` | The four roles, fusion rules F1–F7, fallback |
| `docs/DATA_NOTE.md` | How history was generated, assumptions, limitations |
| `docs/VALIDATION.md`, `docs/VALIDATION_RESULTS.md` | Validation approach and results |
| `docs/RESPONSIBLE_DESIGN.md` | Human review boundaries, guardrails |
| `docs/UI_VALIDATION.md` | Operator UI checked against the rulebook |
| `docs/RULEBOOK_CHECKLIST.md` | Every rulebook requirement with its evidence |
| `docs/api_contract.md`, `docs/schemas/` | API contract between intelligence and UI |
| `loadtest/RESULTS.md` | Load-test method and results |

## Layout

```
app/ingest, app/roles, app/fusion, app/scenarios   ingest + 4 intelligence roles + fusion + scenarios
app/api/intel.py                                   queue, status, DMA detail, scenarios, ingest endpoints
app/api/health.py, admin.py, cases.py              ops endpoints, fault toggles, cases + audit
app/cases, app/core, app/db.py, app/main.py        case service, faults/metrics/logging, DB, app shell
ui/                                                Streamlit operator app (Queue, DMA Detail, Map, Cases, System)
Data_Pack/, data/generated/                        provided data + labelled generated history
docker/, docker-compose.yml, monitoring/           deployment and monitoring
loadtest/, tests/, scripts/, mock/                 load test, tests, validation scripts, contract examples
```
