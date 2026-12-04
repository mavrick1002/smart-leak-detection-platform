# Rulebook checklist (NeuraHack 2026 problem statement)

Status: ✅ done and checked · ⚠️ done, not yet verified in the target environment · ❌ open.
Automated evidence: `pytest -q` runs 111 tests (72 intelligence/ingest/scenario/contract/guardrail tests,
8 platform tests, 2 cross-process cache tests, 5 UI-rule unit tests, 24 UI tests on the real backend including the Overview page and design rules).

## §6 Functional expectations

| Requirement | Status | Evidence |
|---|---|---|
| Ingest ≥ 2 source types | ✅ | Metrics, reports, work orders, pressure, sites, crews, gazetteer (`app/ingest/loader.py`, `tests/test_ingest.py`) |
| ≥ 2 risk pattern types with evidence | ✅ | night-flow uplift, apparent-loss widening, report cluster (unconfirmed), billing artifact, demand surge, aging WO, stale data (`INTELLIGENCE_AND_FUSION.md`) |
| Ranked queue with explicit factors | ✅ | Queue page: per-role factors and the additive "Why this rank" ledger (`test_s6_…`) |
| Lower confidence / safe fallback on missing, late, conflicting data | ✅ | Fusion F1, F4, F5, fallback; UI stale cap (`test_s9_scenario_c_…`, `test_ui_logic.py`) |
| Case workflow assign → act → resolve/escalate, visible status | ✅ | `app/cases/service.py`, Cases page (`test_s4_…`, `tests/test_cases.py`) |
| Operator-facing application | ✅ | Streamlit: Queue, DMA Detail, Map, Cases, System |
| Meaningful AI / ML / NLP / statistics / optimization | ✅ | Robust baseline + CUSUM + decision tree, TF-IDF dedup + fuzzy gazetteer, multi-criteria impact, crew-constrained ranking (`VALIDATION_RESULTS.md`) |
| Reproducible deploy, observability, resilience demo, load test | ✅ | `docker compose --profile monitoring up --build -d` run on a fresh Docker install (no cache): api healthy, ui, Prometheus, Grafana up; load test against the container (`loadtest/RESULTS.md`, run 2) |
| Recommended: map, report NLP BN/EN, Bangla alert | ✅ | Map page; reports role; `alert_bn` on every item |

## §7 Intelligence: ≥ 3 roles + fusion

| Requirement | Status | Evidence |
|---|---|---|
| ≥ 3 roles, each identifiable | ✅ | 4 modules in `app/roles/`; named on every queue card with status |
| Fusion policy layer handles conflict | ✅ | `app/fusion/policy.py` rules F1–F7; conflicts shown in red on the card |
| Emits confidence or `review_required` | ✅ | Every queue item; `test_contract.py` validates the schema |

## §8 Decision support and explainability

| Requirement | Status | Evidence |
|---|---|---|
| Pattern, evidence, impact, next step, caveat | ✅ | Queue card (`test_s8_evidence_impact_sla_next_step_caveat`) |
| Where signals disagree, alternatives, what humans decide | ✅ | Conflict boxes, alternatives table, "Human decides" list |
| Bangla alert | ✅ | Backend template, cites its fields (`test_s8_…bangla_alert`) |
| Extended baseline documented | ✅ | `DATA_NOTE.md`; generated rows labelled and counted on the DMA Detail page |

## §9 Scenarios (B and C must replay correctly)

| Scenario | Status | What happens |
|---|---|---|
| A billing spike | ✅ | JTR-002 billing artifact, `meter_audit_review` |
| **B report flood** | ✅ | DHN-003: 10 reports → 6 distinct → 3 incidents, conflict "SCADA is flat", `field_verify`, confidence 0.40, no crew, stays #3 (`test_s9_scenario_b_…`) |
| **C stale pressure** | ✅ | GUL-014 stale (208 min, rank frozen 14:32), MDP-007 offline (475 min, frozen 10:05), DHN-003 live; confidence 0.35 / 0.30; per-DMA banners (`test_s9_scenario_c_…`) |
| D heat + leak | ✅ | MDP-007 "physical loss with concurrent demand surge (multi-cause)" |
| E case closure | ✅ | WO-8831 closed with owner kept and audited; linked case → resolved; GUL-014 drops to monitor (`test_s9_scenario_e_…`) |
| Import via CLI / API | ✅ | `python -m app.cli replay B`, `POST /api/scenarios/B/replay`, System page buttons (all README CLI commands run, exit 0) |
| B and C replayed together (tie-break) | ✅ | DHN-003 `field_verify` conf 0.40 #3; GUL-014 stale conf 0.35 #1; MDP-007 offline conf 0.30 #2; nothing high |
| ≥ 2 end-to-end flows: detect → explain → prioritize → assign → monitor → recover | ✅ | `scripts/e2e_browser_flows.py`, clicked in Edge: GUL-014 leak → assign → Scenario E → resolved → closed; DHN-003 report flood → assign refused without review → false positive documented (17/17 checks) |

## §10 Application resilience

| Condition | Status | Evidence |
|---|---|---|
| Model unavailable → fallback + manual review | ✅ | `fusion DOWN` toggle (`test_s10_fusion_down_…`) |
| Invalid ingest → reject + log | ✅ | 6 of 6 rejected, shown on the System page (`test_s9_s10_system_…`) |
| Low confidence → human review, no auto-dispatch | ✅ | API review guard (`tests/test_cases.py`) |
| DB issue → cached snapshot / read-only | ✅ | `db DOWN` toggle (`test_s10_db_down_…`) |
| One role down → fuse the rest, surface gap | ✅ | `reports DOWN` toggle (`test_s10_role_down_…`) |

## §11 Deployment and testing

| Area | Status | Evidence |
|---|---|---|
| Deploy: one documented command | ✅ | `docker compose up --build` (README). Run 2026-12-04 on a fresh Docker Desktop install with no image cache: build trains the model inside the image, `/ready` gates the UI, `/health` ok, Data_Pack loaded (8 DMAs, 241 metric rows). Case data survives `restart` and `down`/`up` (named volume). See `docs/screenshots/00_docker_compose_ps.txt` |
| Observe: health, logs, metrics; fusion/case events logged | ✅ | `/health`, `/ready`, `/metrics` (`nrw_*` + HTTP), JSON logs with `fusion_decision`, `audit_event`, `ingest_rejected`, `scenario_replayed` |
| Load: latency and errors at modest concurrency | ✅ | `loadtest/RESULTS.md`: 50 users, 0 errors, p95 20 ms |
| Hygiene: no secrets, input validation, PII redaction | ✅ | `RESPONSIBLE_DESIGN.md`; admin endpoints unauthenticated (documented limitation) |

## §12 Data pack responsibilities

| Requirement | Status | Evidence |
|---|---|---|
| Load all baseline files; run invalid ingest separately; holdout optional | ✅ | `app/ingest/loader.py`, CLI `invalid-test`, `holdout` |
| Ingest matches schemas; extensions documented | ✅ | `Data_Pack/schemas` validation; `DATA_NOTE.md` |
| Extend history, keep originals, label generated rows | ✅ | 224 rows `source=generated`; a test asserts sample rows are unchanged |
| Data note | ✅ | `DATA_NOTE.md` |
| `ground_truth_tag` not used in production | ✅ | Never read by roles/fusion, hidden in the UI; tree trained on a separate synthetic set |

## §13 Deliverables

| # | Deliverable | Status | Where |
|---|---|---|---|
| 1 | Working end-to-end application | ✅ | API + UI, 106 tests |
| 2 | Setup and deployment instructions | ✅ | `README.md` |
| 3 | Architecture diagram | ✅ | `docs/ARCHITECTURE.md` |
| 4 | Evidence for ≥ 3 roles + validation | ✅ | `INTELLIGENCE_AND_FUSION.md`, `VALIDATION*.md` |
| 5 | Operator UI | ✅ | `ui/`, `docs/UI_VALIDATION.md` |
| 6 | Data note + responsible-design note | ✅ | `DATA_NOTE.md`, `RESPONSIBLE_DESIGN.md` |
| 7 | Observability evidence | ✅ | `docs/screenshots/`: `/metrics`, Prometheus target `api` UP, Grafana "NRW Command Platform" (11 panels with live data), UI with Scenario C banners. JSON logs carry fusion_decision, audit, scenario_replayed; no report text in logs |
| 8 | Resilience demonstration | ✅ | System page toggles; table in `ARCHITECTURE.md` |
| 9 | Load-test method and results | ✅ | `loadtest/RESULTS.md` |
| 10 | Live demonstration ready | ⚠️ | Needs a human rehearsal of B and C on the Docker deployment |

## §14 Pre-demo checklist

| Item | Status |
|---|---|
| ≥ 2 ingest source types operational | ✅ |
| ≥ 3 intelligence roles named and demonstrated | ✅ |
| Fusion policy shown on conflicting or multi-role signals | ✅ (Scenario B conflict, A billing, F5 role down) |
| Ranked queue with visible factors | ✅ |
| ≥ 2 risk pattern types with evidence | ✅ |
| Case: owner, status, at least one transition | ✅ |
| Stale or missing data handled safely (rehearse C) | ✅ automated · ⚠️ human rehearsal |
| Report flood without over-certainty (rehearse B) | ✅ automated · ⚠️ human rehearsal |
| Deploy steps work on a clean machine | ✅ (fresh Docker install, no cache; and a clean venv install passing all tests) |
| Architecture diagram and load-test results | ✅ |
| Operator-facing application | ✅ |
| Safe language; no theft-proof claims | ✅ (wording test on every page) |
| Resilience and load-test evidence available | ✅ |

## Integration check after merging Person A and Person B (2026-12-04)

- Person A's 72 tests pass against Person B's real `db`, `faults`, `metrics`, `logging_setup`, `cases/service`, `main`.
- All 19 contract mocks re-exported from the merged API are identical to Person A's (time fields ignored).
- `python -m scripts.validate_models`: real rows ok, scenario checks 11/11, robustness ok (same as before the merge).
- Invalid input returns 404/422 (8 checks); `auto_dispatch` is false on every item.

## Docker validation (2026-12-04)

- Fresh build and start: `docker compose --profile monitoring up --build -d`; api `healthy`, ui/prometheus/grafana up.
- CLI inside the container drives the live API: `docker compose exec api python -m app.cli replay B` / `replay C`
  are reflected immediately by `/api/queue` and the UI.
  This exposed a bug, now fixed: the queue cache only noticed writes made inside the API process, so CLI
  replays were invisible to a running API. The cache key now includes a small database fingerprint
  (`app/fusion/ranker.py::_db_fingerprint`); covered by `tests/test_cross_process_cache.py`.
- Case flow, CSV export, fusion and DB fault toggles, persistence across `restart` and `down`/`up`.
- Load test against the container: 4,570 requests, 0 errors, p95 11 ms.

## Open items (need a person)

1. Rehearse the live demo for B and C.
2. Optional: CI pipeline running `pytest -q`; token on `/api/admin/*`.
