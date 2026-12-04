"""Synthetic data generators (documented in docs/DATA_NOTE.md).

1. generate_history(): extends each DMA's metrics BACKWARDS from its first real row, so temporal
   baselines have a 28-day window. Real rows are never modified. Every generated row carries
   source="generated" and ground_truth_tag="generated_normal" / "generated_billing_batch".

2. synth_eval_dataset(): a separate, fully synthetic, labelled dataset with injected events
   (leak ramps, billing batches, heat surges) used ONLY to train/validate the temporal
   classifier. It never enters the operational database.
"""
from __future__ import annotations

import math
from datetime import timedelta

import numpy as np
import pandas as pd

from app.timeutil import fmt, parse_ts


def _weekly(dow: int) -> float:
    # Friday (dow=4) is the main weekend day in Bangladesh: slightly lower metered use.
    return 1.0 - 0.025 * (dow == 4) + 0.01 * math.sin(2 * math.pi * dow / 7)


def generate_history(anchors: dict[str, dict], days: int = 28, seed: int = 2025) -> list[dict]:
    """anchors: dma_id -> earliest real metric row (typed). Returns generated rows (oldest first)."""
    rng = np.random.default_rng(seed)
    rows: list[dict] = []
    for dma_id in sorted(anchors):
        a = anchors[dma_id]
        start = parse_ts(a["ts"])
        cons0 = float(a["metered_consumption_kl"])
        loss0 = max(float(a["inflow_kl"]) - cons0, 0.02 * cons0)
        nf0 = float(a["night_flow_kl_h"])
        billing_day = int(rng.integers(8, 21))  # one monthly billing batch inside the history
        for d in range(days, 0, -1):
            day = start - timedelta(days=d)
            w = _weekly(day.weekday())
            cons = cons0 * w * (1 + rng.normal(0, 0.012))
            loss = loss0 * (1 + rng.normal(0, 0.08))
            inflow = cons + loss
            nf = nf0 * (1 + rng.normal(0, 0.02))
            nf = min(nf, inflow / 24.0 * 0.95)
            flags, tag = "ok", "generated_normal"
            if d == billing_day:
                cons *= 1.0 + rng.uniform(0.25, 0.38)   # billing batch: consumption only
                flags, tag = "billing_batch", "generated_billing_batch"
            rows.append({
                "dma_id": dma_id,
                "ts": fmt(day),
                "metered_consumption_kl": round(cons, 1),
                "night_flow_kl_h": round(nf, 2),
                "inflow_kl": round(inflow, 1),
                "data_quality_flags": [flags],
                "ground_truth_tag": tag,
            })
    return rows


# --------------------------------------------------------------------------------------------
# Labelled evaluation dataset
# --------------------------------------------------------------------------------------------
LABELS = ["normal", "leak", "billing", "surge", "leak_surge"]


def synth_eval_dataset(seed: int, n_dmas: int = 40, days: int = 60, hard: bool = False,
                       noise_scale: float = 1.0) -> pd.DataFrame:
    """Daily rows for n synthetic DMAs with injected, labelled events.

    hard=True widens noise and event ranges (used as the out-of-distribution test set).
    noise_scale multiplies all noise levels (sensitivity analysis in scripts/validate_models.py).
    Columns: dma_id, ts, metered_consumption_kl, night_flow_kl_h, inflow_kl, flags, label, leak_onset
    """
    rng = np.random.default_rng(seed)
    noise_c, noise_l, noise_nf = (0.018, 0.12, 0.03) if hard else (0.012, 0.08, 0.02)
    noise_c, noise_l, noise_nf = noise_c * noise_scale, noise_l * noise_scale, noise_nf * noise_scale
    out = []
    t0 = parse_ts("2025-09-01T00:00:00Z")
    for i in range(n_dmas):
        dma = f"SYN-{seed}-{i:03d}"
        cons0 = rng.uniform(200, 700)
        loss0 = cons0 * rng.uniform(0.015, 0.08)
        nf0 = (cons0 + loss0) / 24 * rng.uniform(0.35, 0.75)
        leak_on = rng.random() < 0.6
        onset = int(rng.integers(32, days - 4)) if leak_on else None
        ramp = int(rng.integers(1, 6))
        uplift = rng.uniform(0.08, 0.8) if hard else rng.uniform(0.10, 0.7)
        # 40% of leaks get repaired a few days after full onset (label returns to normal)
        repair = (onset + ramp + int(rng.integers(2, 7))) if leak_on and rng.random() < 0.4 else None
        billing_days = set(rng.choice(np.arange(30, days), size=int(rng.integers(0, 3)), replace=False).tolist())
        surge_start = int(rng.integers(30, days - 3)) if rng.random() < 0.5 else None
        surge_len = int(rng.integers(1, 4))
        surge_mag = rng.uniform(0.04, 0.12)
        for d in range(days):
            day = t0 + timedelta(days=d)
            w = _weekly(day.weekday())
            cons = cons0 * w * (1 + rng.normal(0, noise_c))
            loss = loss0 * (1 + rng.normal(0, noise_l))
            nf = nf0 * (1 + rng.normal(0, noise_nf))
            leak = onset is not None and d >= onset and (repair is None or d < repair)
            surge = surge_start is not None and surge_start <= d < surge_start + surge_len
            billing = d in billing_days
            if leak:
                frac = min(1.0, (d - onset + 1) / ramp)
                extra_h = nf0 * uplift * frac                 # leak adds constant flow all day
                nf += extra_h
                loss += extra_h * 24 * rng.uniform(0.7, 1.0)
            if surge:
                bump = cons * surge_mag
                cons += bump
                # inflow follows demand; night flow ~flat
            inflow = cons + loss
            flags = "ok"
            if billing:
                cons *= 1 + rng.uniform(0.25, 0.40)
                flags = "billing_batch" if rng.random() < 0.8 else "ok"  # 20% unflagged artifacts
            label = "billing" if billing else ("leak_surge" if leak and surge else "leak" if leak else "surge" if surge else "normal")
            out.append({
                "dma_id": dma, "ts": fmt(day),
                "metered_consumption_kl": round(cons, 1), "night_flow_kl_h": round(min(nf, inflow / 24 * 0.97), 2),
                "inflow_kl": round(inflow, 1), "flags": flags, "label": label,
                "leak_onset": fmt(t0 + timedelta(days=onset)) if onset is not None else None,
            })
    return pd.DataFrame(out)
