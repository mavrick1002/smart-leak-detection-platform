# Validation results (generated)

Generated 2026-12-04 07:03 UTC by `python -m scripts.validate_models`. Method: see docs/VALIDATION.md. `ground_truth_tag` is used here only, never in ranking.

## 1. Temporal classifier on held-out synthetic data

Train: seed 42, 40 DMAs x 60 days (normal noise). Test: seed 7 **hard** variant, 60 DMAs x 60 days, 3180 scored DMA-days (first 7 days without baseline excluded). Labels come from the generator.

| Method | Macro-F1 | Leak recall | Leak precision | False leak calls on billing days | on surge-only days |
|---|---|---|---|---|---|
| Rules (primary) | 0.705 | 0.976 | 0.976 | 3 / 63 | 0 / 36 |
| Decision tree (second opinion) | 0.751 | 0.994 | 0.900 | 0 / 63 | 1 / 36 |
| Naive baseline (night flow > +15%) | 0.378 | 0.899 | 0.961 | 12 | 0 |

Rule/tree agreement: 91.8% of days (disagreement lowers confidence in production).

Confusion matrix (rules; rows = truth, cols = predicted):

| truth \ pred | normal | leak | billing | surge | leak_surge |
|---|---|---|---|---|---|
| normal | 2709 | 5 | 0 | 40 | 0 |
| leak | 8 | 309 | 0 | 0 | 1 |
| billing | 0 | 3 | 60 | 0 | 0 |
| surge | 16 | 0 | 0 | 20 | 0 |
| leak_surge | 0 | 8 | 0 | 0 | 1 |

Leak onset detection (rules): 30/30 leaks detected; median delay 0.0 days, 90th pct 1.0 days (ramps take 1-5 days; small uplifts < 8% are intentionally not flagged).

```
              precision    recall  f1-score   support

      normal       0.99      0.98      0.99      2754
        leak       0.95      0.97      0.96       318
     billing       1.00      0.95      0.98        63
       surge       0.33      0.56      0.42        36
  leak_surge       0.50      0.11      0.18         9

    accuracy                           0.97      3180
   macro avg       0.76      0.71      0.70      3180
weighted avg       0.98      0.97      0.98      3180

```

## 2. Real Data_Pack rows with ground_truth_tag

Includes scenario A and D overlays and the holdout injection (BRD-005 leak, UTT-011 negative control).

| DMA | ts | ground_truth_tag | rule label | tree label | correct |
|---|---|---|---|---|---|
| DMA-BRD-005 | 2025-12-02T00:00:00Z | physical_leak_onset | leak | leak | yes |
| DMA-DHN-003 | 2025-11-30T00:00:00Z | billing_batch_artifact | billing | billing | yes |
| DMA-GUL-014 | 2025-12-01T00:00:00Z | physical_leak_onset | leak | leak | yes |
| DMA-JTR-002 | 2025-12-02T00:00:00Z | billing_batch_artifact | billing | billing | yes |
| DMA-MDP-007 | 2025-11-29T00:00:00Z | heat_demand_surge | surge | surge | yes |
| DMA-MDP-007 | 2025-11-30T00:00:00Z | physical_leak_onset | leak | leak_surge | yes |
| DMA-MDP-007 | 2025-12-01T00:00:00Z | physical_leak_onset | leak | leak_surge | yes |
| DMA-MDP-007 | 2025-12-02T00:00:00Z | physical_leak_onset | leak | leak_surge | yes |
| DMA-MDP-007 | 2025-12-03T00:00:00Z | heat_demand_surge | leak_surge | billing | yes |
| DMA-UTT-011 | 2025-12-02T00:00:00Z | ok | normal | normal | yes |

**10/10 tagged real rows classified correctly by the rules.** (`heat_demand_surge` on MDP-007 2025-12-03 is correct as `leak_surge`: the leak is still running.)

## 3. Scenario and ranking checks

| Check | Observed | Pass |
|---|---|---|
| B: DHN-003 dedup raw -> copy clusters -> incidents | 10 -> 6 -> 3 | PASS |
| B: verification-first | field_verify | PASS |
| B: no over-certainty | confidence 0.4 (low) | PASS |
| B: review_required | True | PASS |
| C: DMA-GUL-014 confidence drops | 0.69 -> 0.349 | PASS |
| C: DMA-GUL-014 original metrics timestamp kept | 2025-12-01T00:00:00Z | PASS |
| C: DMA-MDP-007 confidence drops | 0.69 -> 0.3 | PASS |
| C: DMA-MDP-007 original metrics timestamp kept | 2025-12-01T00:00:00Z | PASS |
| C: DHN-003 (live feed) unaffected | 0.69 -> 0.69 | PASS |
| Baseline: top-2 = the two physical-loss DMAs | DMA-GUL-014, DMA-MDP-007 | PASS |
| Baseline: JTR-002 (hospital, no meter signal) not in top-2 | rank 4 | PASS |

## 4. Robustness

### 4a. Noise sensitivity (rules, seed 7 hard set)

| Noise scale | Leak recall | Leak precision | False leak calls on billing + surge days |
|---|---|---|---|
| x0.5 | 0.979 | 0.991 | 3 |
| x1 | 0.976 | 0.976 | 3 |
| x2 | 0.905 | 0.761 | 5 |

Halving the noise changes little. Doubling it costs both recall (small leaks sink into the noise band) and precision (more noisy days cross the gate); false calls on billing and surge days stay few because those patterns are recognised first. Field data noisier than 2x the hard set would need the thresholds re-tuned.

### 4b. Fusion weight sweep (each suspicion weight x0.5 and x1.5)

| Weight changed | Top-2 = GUL-014, MDP-007 | B verification-first, conf <= 0.45 | C rank kept, conf drop > 0.2 |
|---|---|---|---|
| temporal x0.5 | PASS | PASS | PASS |
| temporal x1.5 | PASS | PASS | PASS |
| hydraulic x0.5 | PASS | PASS | PASS |
| hydraulic x1.5 | PASS | PASS | PASS |
| reports x0.5 | PASS | PASS | PASS |
| reports x1.5 | PASS | PASS | PASS |

### 4c. Role ablation (one role DOWN at a time)

| Role down | GUL-014 rank / conf | MDP-007 rank / conf | DHN-003 after B: step / conf | Fallback |
|---|---|---|---|---|
| none | 1 / 0.69 | 2 / 0.69 | field_verify / 0.4 | False |
| temporal | 1 / 0.529 | 2 / 0.524 | monitor / 0.516 | False |
| hydraulic | 1 / 0.6 | 2 / 0.597 | field_verify / 0.4 | False |
| reports | 2 / 0.6 | 1 / 0.6 | meter_audit_review / 0.6 | False |
| impact | 1 / 0.6 | 2 / 0.6 | field_verify / 0.4 | False |

No single role failure pushes the two physical-loss DMAs out of the top 2, and every item is then capped at confidence 0.60 with review required. Known gap: with the temporal role down, rule F1 cannot see that SCADA is flat, so the scenario B report cluster falls back to monitor (still review required).

### 4d. Confidence monotonicity (GUL-014, same data, only the pressure feed status changes)

live 0.69 > stale 0.45 > offline 0.3: PASS (hard caps 0.45 stale / 0.30 offline)
