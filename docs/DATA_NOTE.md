# Data note: augmentation, assumptions, limitations

All data is synthetic. No real customer data or PII is used.

## 1. What was loaded

| Source | Rows | Notes |
|---|---|---|
| `samples/dma_master.csv` | 8 DMAs | Reference list for every `dma_id` check |
| `samples/dma_metrics.csv` | 17 | **Kept unchanged** (`source=sample`). A test asserts the stored values equal the CSV |
| `samples/citizen_reports.csv` | 5 | Bangla / English / Banglish |
| `samples/work_orders.csv` | 4 | The literal `null` in `assignee_role` is stored as NULL |
| `samples/pressure_events.csv` | 3 | `ts_end` empty = event still running |
| `samples/critical_sites.csv`, `crews.csv`, `landmark_gazetteer.csv` | 5 / 5 / 8 | |
| `samples/dma_boundaries.geojson` | 2 polygons | The other 6 DMAs are shown as centroid markers only |
| `samples/invalid_ingest.csv` | 6 | Ingested separately: **all 6 rejected and logged** with reasons |
| `samples/holdout_injection.csv` | 2 | Optional self-test only (`python -m app.cli holdout`) |
| **Generated history** | 224 | `data/generated/dma_metrics_history.csv`, `source=generated` |

## 2. How the history was extended (required by section 12)

The starter metrics cover 4 days for 3 DMAs and 1 day for the other 5. Temporal baselines need weeks.

**Generator:** `app/ingest/generator.py::generate_history`. Seed `2025` (`NRW_HISTORY_SEED`), 28 days (`NRW_HISTORY_DAYS`).

- For each DMA the **earliest real row is the anchor**. The generator writes the 28 days *before* it,
  so real rows are never touched and the series joins without a jump.
- Each generated day:
  - consumption = anchor × weekly factor × (1 + N(0, 1.2%)). Friday is −2.5% (Bangladesh weekend).
  - apparent loss = anchor loss × (1 + N(0, 8%)), and inflow = consumption + loss.
  - night flow = anchor night flow × (1 + N(0, 2%)), capped below inflow/24 (README invariant).
- One **monthly billing batch** per DMA is placed inside the history (consumption +25–38%,
  inflow unchanged, flag `billing_batch`). This exercises the artifact rule and shows that
  flagged days are kept out of the baseline.
- Each generated row is labelled `source=generated` and `ground_truth_tag=generated_normal` or `generated_billing_batch`.
- Regenerate with `python -m app.cli regenerate-history`.

**Separate labelled evaluation set:** `synth_eval_dataset()` creates 40–60 synthetic DMAs × 60 days with injected
leak ramps (night flow +8–80% over 1–5 days, 40% later repaired), billing batches (20% of them *unflagged*)
and heat surges (consumption and inflow +4–12%, night flow flat). It is used only to train and validate the
temporal decision tree. It never enters the operational database.

## 3. Ingest rules and handled quirks

- Validation is **schema-driven**. Each CSV row is converted to the types in `Data_Pack/schemas/*.schema.json`
  and checked with `jsonschema`. On top of that:
  - every timestamp must be UTC ISO-8601;
  - `dma_id` must exist in `dma_master`;
  - `night_flow_kl_h < inflow_kl/24` (README invariant; billing rows exempt).
- Every rejected row goes to `ingest_rejection` (reasons, PII-redacted raw row) and to a JSON log line
  `ingest_rejected`. It is also counted in `nrw_ingest_rows_total{result="rejected"}`.
- `data_quality_flags`: a pipe-separated string in CSV is split into an array, as in the schema.
- `duplicate_of` is trusted when present. Other duplicates are found with character n-gram TF-IDF
  cosine ≥ 0.80 within 120 min and the same DMA.
- Wrong `language` labels are kept but corrected by a script-ratio detector (`language_detected`).
- Reports without `dma_id_hint` are mapped in this order: landmark field → text alias (longest match)
  → fuzzy alias (≥ 90) → coordinates (≤ 1.5 km). A broad name alone ("Mirpur", "Dhanmondi",
  "Mohammadpur") or several matching DMAs → `needs_review`, never guessed.
- **Scenario B**'s 18:00Z metric overlay is a same-day point check (`is_intraday`). It is not added to the
  daily baseline and does not advance CUSUM.
- **Scenario C**'s overlay rows carry flags only. They go to `metric_flag_overlay` and the last known readings keep
  their original `ts`. Feed status per sensor goes to `pressure_feed_status`.
- **Scenario E** updates WO-8831 in place. `assignee_role` (the owner) is preserved, the change is written to the
  audit log, and the normalised metric row is ingested as a new observation.
- `ground_truth_tag` is stored but **only read by `scripts/validate_models.py`**. A test checks with an AST scan
  that the ranking code (`app/roles`, `app/fusion`) never references it.

## 4. Key assumptions

1. **Operational "now"** = `2025-12-01T18:00:00Z` (midnight local), or the newest operational timestamp if
   later (scenarios A, D and E move it to 12-02 or 12-03). Override with `NRW_AS_OF`.
2. `sla_hours_remaining` is valid at that snapshot time. Later times subtract the elapsed hours.
3. The crew roster describes the 2025-12-01 shifts. For later as-of times the stated statuses are assumed to
   continue, and the UI says so.
4. Critical-site distance is measured from the DMA centroid (no pipe network is given). The radius is 400 m.
5. Estimated loss band = [excess apparent loss, excess night flow × 24]. It is a rough range, not a measurement.
6. Report recency half-life is 12 h. The window is 24 h. Social posts weigh 0.5 and app/call centre 1.0.

## 5. Limitations (stated honestly)

- **The baseline is mostly generated** (81–100% of the 28-day window). Every affected queue item shows this
  caveat, and fusion rule F7 caps confidence at 0.69 ("medium"): the system is never "high" on a baseline
  it generated itself. With real history (generated share ≤ 75%) the cap switches off by itself.
- The tree is trained on our own generator. To limit circularity it is tested on a different seed with more
  noise, and on the 10 tagged real rows (see `VALIDATION_RESULTS.md`).
- The baseline freeze (during a CUSUM alarm) is released only when the CUSUM returns to zero. After a repair
  that takes a few days; the 8% night-flow gate stops false leak calls in the meantime.
- Report incidents assume one intent per incident within 2 h. Two different problems with the same intent in the
  same DMA and window would be merged; the raw and copy-cluster counts stay visible next to the incident count.
- There is no pressure baseline per sensor, so pressure stress uses severity, kPa and recency only.
- The intent lexicon is small (about 25 phrases). New slang will fall into `vague`, and vague reports are down-weighted.
- Weak spots on the hard synthetic test: `surge` (F1 about 0.4) and `leak_surge` (9 examples). Very small leaks
  (< 8% night-flow uplift) are not flagged on purpose, which delays detection of slow ramps by about a day.
- Known false-positive types: billing batches, heat-driven demand and viral social posts. Each has a dedicated
  rule, and each is shown as an alternative hypothesis in the queue.
