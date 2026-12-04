# Load test: method and results

## Method

| Item | Value |
|---|---|
| Tool | Locust 2.32.5, headless (`loadtest/locustfile.py`) |
| Path under test | Prioritization API: `GET /api/queue` (60 % of requests), plus `GET /api/status` (20 %), `GET /api/cases` (10 %), `GET /health` (10 %), i.e. what an operator console polls |
| Concurrency | 50 simulated operators, spawn rate 10/s, think time 0.5–2 s |
| Duration | 2 minutes |
| Target | Merged API (intelligence + platform), started from exactly the files the API Docker image copies (`app/`, `Data_Pack/`, `data/generated/`), one uvicorn worker, SQLite, baseline loaded, model trained at build step |
| Machine | Intel Core Ultra 5 125U (12 cores / 14 threads), 7.5 GB RAM, Windows 11 Pro; load generator on the same machine |
| Date | 2026-12-04 |

Command:

```bash
locust -f loadtest/locustfile.py --headless -u 50 -r 10 -t 2m --host http://127.0.0.1:8000 \
       --csv loadtest/results/run --html loadtest/results/run.html
```

Use `127.0.0.1`, not `localhost`: on Windows `localhost` tries IPv6 first and adds ~2 s per new
connection, which inflates p95/p99.

## Results

| Endpoint | Requests | Failures | p50 (ms) | p95 (ms) | p99 (ms) | Max (ms) | req/s |
|---|---|---|---|---|---|---|---|
| `GET /api/queue` | 2,799 | 0 (0.00 %) | 7 | 16 | 47 | 170 | 23.9 |
| `GET /api/status` | 912 | 0 (0.00 %) | 11 | 26 | 43 | 72 | 7.8 |
| `GET /api/cases` | 438 | 0 (0.00 %) | 6 | 20 | 59 | 73 | 3.7 |
| `GET /health` | 440 | 0 (0.00 %) | 5 | 15 | 50 | 66 | 3.8 |
| **All** | **4,589** | **0 (0.00 %)** | **7** | **20** | **49** | **170** | **39.2** |

Raw output: `loadtest/results/run_stats.csv`, `run_failures.csv`, `run.html`.

## Run 2: against the Docker deployment (`docker compose up`)

Same mix, 50 users, 2 minutes, against the `api` container (Docker Desktop 29.10.1, WSL 2), 2026-12-04.
Raw output: `loadtest/results/docker_stats.csv`, `docker.html`.

| Endpoint | Requests | Failures | p50 (ms) | p95 (ms) | p99 (ms) | Max (ms) | req/s |
|---|---|---|---|---|---|---|---|
| `GET /api/queue` | 2,705 | 0 (0.00 %) | 6 | 10 | 28 | 180 | 22.9 |
| `GET /api/status` | 935 | 0 (0.00 %) | 7 | 13 | 41 | 190 | 7.9 |
| `GET /api/cases` | 465 | 0 (0.00 %) | 5 | 10 | 17 | 44 | 3.9 |
| `GET /health` | 465 | 0 (0.00 %) | 5 | 9 | 43 | 160 | 3.9 |
| **All** | **4,570** | **0 (0.00 %)** | **6** | **11** | **30** | **190** | **38.8** |

## Interpretation

- The queue is cached server-side and rebuilt only when data or faults change, so polling is cheap.
  A full rebuild (all four roles + fusion + ranking) runs after a scenario replay or fault toggle;
  its duration is exported as `nrw_queue_build_seconds` on `/metrics`.
- 0 errors at 50 concurrent operators. A control room has a handful of operators, so this is well above
  the expected load.

## Limitations

- Single machine, generator and API share the CPU; no network latency.
- One uvicorn worker by design (fault toggles and the queue cache live in process memory with SQLite).
  Scaling out would need a shared cache and a server database.
- Read-heavy mix; write paths (case actions, scenario replay) were not load-tested.
