# API contract v1 (Person A → Person B)

This is the only interface between the intelligence backend (Person A) and the UI (Person B).
Machine-checkable JSON Schemas are in `docs/schemas/`. Example payloads for every state are in
`mock/`. They are exported from the real API by `python -m scripts.export_mocks`, not hand-written.

**Change rule:** new fields may be **added**. Existing fields are never removed or renamed
without telling the other person. `tests/test_contract.py` fails if the API drifts from the schemas.

Base URL in docker-compose: `http://api:8000`. Locally: `http://localhost:8000`.

## Endpoints

| Method | Path | Owner | Returns | Schema / mock |
|---|---|---|---|---|
| GET | `/api/queue[?limit=N]` | A | Ranked queue, one item per DMA (8); `limit` (1–500) returns only the top N | `queue.schema.json` / `mock_queue*.json` |
| GET | `/api/status` | A | Banners, role health, faults, counts | `status.schema.json` / `mock_status*.json` |
| GET | `/api/dma/{dma_id}` | A | Detail page data (history, reports, WOs, sites, polygon) | `dma_detail.schema.json` / `mock_dma_detail_*.json` |
| GET | `/api/scenarios` | A | Scenario catalogue A–E with `applied` flag | `scenarios.schema.json#ScenarioInfo` / `mock_scenarios.json` |
| POST | `/api/scenarios/{A..E}/replay` | A | Replay result plus new top 5 | `scenarios.schema.json#ReplayResult` / `mock_replay_B.json`, `mock_replay_C.json` |
| POST | `/api/reset` | A | Wipe and reload baseline (also calls B's `reset_cases`) | `{status, loaded{...}}` |
| GET | `/api/ingest/rejections` | A | Rejected rows with reasons | `rejections.schema.json` / `mock_rejections.json` |
| POST | `/api/ingest/invalid-test` | A | Ingest `invalid_ingest.csv` (expects 6/6 rejected) | `{file, rows, accepted, rejected}` |
| POST | `/api/ingest/holdout` | A | Apply holdout self-test | `{applied[], result[]}` |
| POST | `/api/admin/faults` `{role, down}` | B | Fault toggles: `temporal`, `hydraulic`, `reports`, `impact`, `fusion`, `db` | current FAULTS dict |
| GET | `/api/cases`, `POST /api/cases/{id}/action`, `GET /api/cases/{id}/audit`, `GET /api/audit/export` | B | Case workflow | B defines |
| GET | `/health`, `/version`, `/metrics` | B | Ops endpoints | — |
| GET | `/ready` | A | Readiness probe: 200 `{status, dmas, metric_rows}` once data and model are loaded, else 503. Use it for the compose healthcheck | — |

`/api/queue` is cached on the server and rebuilt only when data or faults change. Polling it every
5–10 s is safe. Measured locally: about 2 ms per cached call. This is the path to use for the load test.

## Queue item fields (`GET /api/queue` → `QueueItem[]`, sorted by `rank`)

| Field | Type | UI meaning |
|---|---|---|
| `rank` | int | 1 = investigate first |
| `dma_id`, `dma_name`, `zone_code` | str | Zone codes are invented; do not expand them into area names |
| `lat`, `lon` | float | DMA centroid, for the map marker |
| `priority_score` | 0–1 | What the queue is sorted by: suspicion × (0.5 + 0.5 × impact) |
| `confidence` | 0–1 | How sure the system is about this assessment |
| `confidence_band` | `low` (< 0.45) / `medium` / `high` (≥ 0.70) | Badge colour |
| `review_required` | bool | **true → show "Human review required" and disable any one-click dispatch** |
| `auto_dispatch` | always `false` | The platform never dispatches by itself |
| `fallback` | bool | true → fallback ranker produced this item (show a red banner) |
| `pattern` | enum[] | `night_flow_uplift`, `apparent_loss_widening`, `report_cluster`, `report_cluster_unconfirmed`, `pressure_event`, `aging_work_order`, `billing_artifact`, `demand_surge`, `stale_data`, `normal` |
| `headline` | str | One-line summary in cautious wording |
| `factors.{temporal,hydraulic,reports,impact}` | 0–1 or **null** | Factor bars. `null` = role down or no data for this DMA: draw a grey bar marked "n/a" |
| `role_status.{...}` | `ok` / `degraded` / `down` / `no_data` | Badge per role. `degraded` = stale/offline feed; `down` = role failed |
| `signals` | object | Numbers for alert text and cards (see below) |
| `evidence` | str[] | Bullet list, each item cites stored values |
| `conflicts` | str[] | Where signals disagree. Show prominently (amber) |
| `caveats` | str[] | What the system is unsure about (grey/italic) |
| `alternatives` | `{hypothesis, verdict, reason}[]` | "Alternatives considered" table. verdict ∈ `supported` / `partial` / `rejected` / `unknown` |
| `human_decisions` | str[] | "What humans still decide" box |
| `next_step` | `acoustic_verify` / `field_verify` / `meter_audit_review` / `dma_review` / `monitor` | Recommended safe next step |
| `next_step_label` | str | Human-readable next step |
| `alert_bn` | `{text, cites[]}` | **New in fusion-v1.1.** Bangla alert for the operator, from a fixed template over this item's fields. Show `text`; `cites` = fields it quotes |
| `rules_fired` | (`F1`…`F7`, `FALLBACK`)[] | **New in fusion-v1.1.** Which fusion rules fired. Show as small chips. `F6` = strong single-source signal, so review is required; `F7` = baseline mostly generated, so confidence is at most medium |
| `ledger` | object or null | **New in fusion-v1.1.** Additive score breakdown: `temporal + hydraulic + reports + corroboration + rule_adjustment = suspicion`; `suspicion × impact_multiplier = priority_score`. Good for a stacked bar or a "why this rank" table. `null` in fallback mode |
| `dispatchable_crew` | str or null | Crew that *could* take it (respects CREW-N1's limit of 2). A suggestion only |
| `crew_note` | str | Why that crew, or why no crew is free |
| `work_orders` | `{wo_id, type, status, age_days, sla_hours_remaining, assignee_role}[]` | Owner = `assignee_role` (may be null) |
| `critical_sites` | `{site_id, name, site_type, distance_m}[]` | Sites within 400 m |
| `data_freshness` | object | `metrics_ts` (observation time, kept even when stale), `metrics_flags`, `pressure_feed_status` (`live`/`stale`/`offline`/`unknown`), `pressure_last_live`, `pressure_delay_min`, `reports_last_ts`, `rank_frozen_at` (**new in v1.1**: set when the feed is stale/offline; the rank is kept on last-known data from this time. Show "rank frozen since …") |
| `as_of` | ISO UTC | Operational "now" of this ranking |
| `policy_version`, `model_version` | str | Show in the footer (recommended by the brief) |

### `signals` (all may be null when the role is down)

`night_flow_kl_h`, `night_flow_baseline_kl_h`, `night_flow_uplift_pct`, `apparent_loss_kl`,
`apparent_loss_baseline_kl`, `est_loss_band_kl_day` ([lo, hi] or null), `reports_raw_24h`,
`reports_distinct_24h`, `reports_incidents_24h` (**new in v1.1**: copy clusters merged by DMA + intent + 2 h, so a Bangla post and its English copy count once), `reports_raw_6h`, `social_share`, `oldest_open_wo_days`,
`min_sla_hours_remaining`, `critical_sites_within_400m`, `pressure_event_active`, `pressure_delay_min`.

## Rules for the UI

1. **Never auto-dispatch.** Assign is always a human click. If `review_required` is true, the
   Assign button may open a confirmation dialog ("Reviewed by …") but must not dispatch directly.
2. Show `conflicts` and `caveats` next to the score, not hidden behind a click.
3. A `null` factor means "n/a", not 0.
4. Banners come from `/api/status.banners` (level `info` / `warning` / `error`). Show them at the top of every page.
5. Use cautious wording only: "suspected loss", "needs verification", "unusual pattern". Never "theft" or "illegal".
6. Bangla alert: **use `alert_bn.text` as is** (new in fusion-v1.1). The backend builds it from the item's
   own fields only; `alert_bn.cites` lists them. Do not rebuild it in the UI or add numbers to it.

## Which mock to use for which screen

| Mock file | Use it to build |
|---|---|
| `mock_queue.json` | Normal queue (GUL-014 #1, MDP-007 #2, both get CREW-N1) |
| `mock_queue_scenario_B.json`, `mock_replay_B.json`, `mock_dma_detail_DMA-DHN-003_scenario_B.json` | Report flood: DHN-003 `field_verify`, low confidence, conflict text, dedup 10→6 |
| `mock_queue_scenario_C.json`, `mock_status_scenario_C.json`, `mock_replay_C.json` | Stale/offline banners, degraded role badges, delay minutes |
| `mock_queue_scenario_A.json` | Billing artifact on JTR-002 |
| `mock_queue_scenario_D.json` | Multi-cause headline on MDP-007 |
| `mock_queue_scenario_E.json` | WO-8831 closed, GUL-014 drops |
| `mock_queue_scenario_BC.json` | Tie-break replay (B and C together) |
| `mock_queue_role_down_reports.json`, `mock_status_role_down_reports.json` | "Reports role DOWN: fused 3/4" |
| `mock_queue_fallback.json`, `mock_status_fallback.json` | Fallback ranker (red banner, every item needs review) |
| `mock_dma_detail_DMA-GUL-014.json` | Detail page: chart (`metrics[]`, generated rows marked with `source`), reports with clusters, WOs, sites, polygon |
| `mock_rejections.json` | Ingest rejection table |
| `mock_status.json`, `mock_scenarios.json` | Header and scenario buttons |
