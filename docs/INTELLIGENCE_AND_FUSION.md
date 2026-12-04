# Intelligence roles and fusion policy (evidence for the "≥3 roles + fusion" requirement)

```mermaid
flowchart LR
  subgraph Ingest
    CSV[CSV / JSON files] --> V[Schema validation<br/>reject + log]
    V --> DB[(SQLite)]
    G[History generator<br/>source=generated] --> DB
  end
  DB --> R1[Role 1 Temporal / NRW<br/>robust baseline, CUSUM,<br/>rules + decision tree]
  DB --> R2[Role 2 Hydraulic / stress<br/>pressure severity x recency,<br/>WO age, feed freshness]
  DB --> R3[Role 3 Citizen reports NLP<br/>BN/EN/Banglish normalise,<br/>landmark->DMA, TF-IDF dedup]
  R1 --> R4[Role 4 Impact ranker<br/>loss band, sites within 400 m,<br/>population, SLA]
  R1 & R2 & R3 & R4 --> F{Fusion policy v1<br/>conflict rules F1-F6}
  F --> RK[Ranker + crew limits<br/>CREW-N1 max 2 jobs]
  RK --> Q[/GET /api/queue/]
  F -. fusion down .-> FB[Fallback ranker<br/>rules only, review_required]
  FB --> Q
```

Each role is a separate module with the same output type (`RoleResult`: score, confidence, status, patterns,
evidence, caveats, signals). Each role is timed, counted and fault-injectable, and **all four change the rank**.

| Role | Module | Technique | Output used in fusion |
|---|---|---|---|
| 1. Temporal / NRW anomaly | `app/roles/temporal.py` | Per-DMA trailing 28-day **robust baseline (median / MAD)**, **frozen at the drift onset while a CUSUM alarm is active** (a long leak is not absorbed into "normal"), night-flow z scale floored at 3% of the median, robust z-scores for night flow, apparent loss, consumption and inflow, **CUSUM** on night-flow z (k = 0.5, h = 5), transparent pattern **rules** (leak / billing artifact / demand surge / multi-cause), plus a **DecisionTree** (depth 5) trained on labelled synthetic data as a second opinion | Suspicion score (weight 0.5), loss signals; disagreement between rules and tree lowers confidence |
| 2. Hydraulic / stress | `app/roles/hydraulic.py` | Hybrid rules: pressure severity × recency decay (24 h) × low-kPa bonus, plus age of open leak-related work orders; **feed freshness** (stale → factor frozen, ×0.5 confidence; offline → ×0.25) | Suspicion (0.25), corroboration, degraded status |
| 3. Citizen reports NLP | `app/roles/reports.py` | Unicode NFC, Bangla digits, chandrabindu folding; script-ratio **language detection**; gazetteer + **RapidFuzz** fuzzy alias + geo mapping; intent lexicon; **char n-gram TF-IDF cosine** + time window + `duplicate_of` → union-find copy clusters, then **incidents** = clusters with the same (DMA, intent) within 2 h (script-independent: a Bangla post and its English copy have TF-IDF cosine ≈ 0.06 but the same DMA and intent); channel weights, 12 h half-life, breadth bonus min(1 + 0.3 × (clusters − 1), 2) | Suspicion (0.25) from *distinct incidents*, not raw posts; social share lowers confidence |
| 4. Impact ranker | `app/roles/impact.py` | Multi-criteria: 0.35 loss band + 0.30 critical sites (haversine ≤ 400 m) + 0.15 population + 0.20 SLA urgency; the shown loss band widens ±25% when temporal inputs are stale (the score keeps the point band, so uncertainty never raises priority) | Priority multiplier (0.5 + 0.5 × impact) |
| Fusion + ranking | `app/fusion/policy.py`, `ranker.py` | Policy layer with explicit conflict rules; greedy crew assignment with capacity and crew-type constraints; fallback ranker | `priority_score`, `confidence`, `review_required`, `next_step`, `alternatives`, `human_decisions` |

## Fusion policy fusion-v1.1

- `suspicion` = weighted mean of the available roles' scores (temporal 0.5, hydraulic 0.25, reports 0.25),
  +0.05 when a meter leak is corroborated by pressure/work-order stress (≥ 0.4) or reports (≥ 0.3).
- `priority = suspicion × (0.5 + 0.5 × impact)`.
- `confidence` = weighted mean of the roles' self-confidence (temporal 0.4, the others 0.2 each),
  ×1.1 when corroborated, ×0.9 for a single-source signal, then the conflict rules below.
- `review_required` = confidence < 0.60, **or** any conflict, **or** any role degraded or down, **or** F6.
- Every item carries `rules_fired` and an additive `ledger`
  (`temporal + hydraulic + reports + corroboration + rule_adjustment = suspicion`, `suspicion × impact_multiplier = priority_score`),
  so the rank can be explained term by term. A test checks the sum for every scenario.

| Rule | Trigger | Action |
|---|---|---|
| **F1 reports vs SCADA** | reports ≥ 0.5, temporal < 0.3, hydraulic < 0.3 | Verification-first (`field_verify`), report-driven suspicion = 0.5 × reports, hydraulic confidence halved, **confidence ≤ 0.40**, pattern `report_cluster_unconfirmed` |
| **F2 billing artifact** | latest reading has the billing signature | Suspicion ≤ 0.15, `meter_audit_review`, confidence ≤ 0.55 |
| **F3 work order without signal** | open `suspected_leak` WO, temporal < 0.3 | `dma_review` (analyst desk check before dispatch) |
| **F4 stale data** | metric overlay `stale` / feed stale / feed offline | Confidence ×0.8 / ×0.8 / ×0.7 on top of the roles' own penalties, **hard caps 0.45 (stale) / 0.30 (offline)** so live > stale > offline always; **freeze, don't shrink**: the rank is kept on last-known data and `data_freshness.rank_frozen_at` says since when; original timestamps kept; review required |
| **F5 role down** | fault or exception in a role | Fuse the remaining roles; the factor is `null`; confidence ×0.85 and ≤ 0.60; caveat "X role DOWN: fused 3/4" |
| **F6 strong single-source signal** | temporal leak, but neither pressure/WO stress (≥ 0.4) nor reports (≥ 0.3) corroborate | `acoustic_verify` stays the step, but **review required** and a caveat names the single source (e.g. the holdout BRD-005 leak, scenario D) |
| **F7 generated baseline** | > 75% of the temporal baseline window is generated history | Confidence ≤ 0.69 (at most "medium") plus a caveat; switches off once real history dominates |
| **Fallback** | `fusion` fault, fusion exception or ≥ 3 roles down | Rule-only ordering (WO priority hint, raw report count, critical site); every item `fallback=true`, confidence 0.25, no crew suggestion |
| **DB fault** | `db` fault | Last good queue served read-only, marked, every item review_required |

**Multi-cause (scenario D):** when the leak rule and the surge rule both fire, the headline says so. The
`demand_surge` alternative is `partial`: the surge explains the extra consumption but not the night-flow step.

## How to show each role in the demo

1. `GET /api/queue` → `factors` bars (four numbers) and `role_status` badges per DMA.
2. `POST /api/admin/faults {"role":"reports","down":true}` → the reports bar turns grey ("n/a"), a banner appears,
   GUL-014's confidence drops, and the caveat reads "Reports role DOWN: fused 3/4 roles".
3. Scenario B → F1 fires on DHN-003 (conflict text, `field_verify`, confidence 0.40).
4. Scenario C → F4 on GUL-014 and MDP-007 (confidence 0.83 → 0.35 and 0.83 → 0.30).
5. `GET /metrics` → `nrw_role_runs_total{role=...}`, `nrw_role_latency_seconds`, `nrw_fusion_decisions_total`.

## Bangla alert (`alert_bn`)

`app/fusion/alert_bn.py` fills a fixed Bangla template from the queue item's own fields only (pattern, report
counts, night-flow uplift, loss band, critical sites, open WO age, feed delay, `rank_frozen_at`, confidence,
next step, review). No LLM is used and no reading is invented. `cites` lists every field quoted, and a test
checks that each one exists and that the numbers match. Wording stays cautious ("সম্ভাব্য অপচয়", "যাচাই প্রয়োজন").
Fallback and DB-snapshot items start with a warning sentence.
