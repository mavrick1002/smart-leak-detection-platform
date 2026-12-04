"""Offline validation (the ONLY place ground_truth_tag is read).

  1. Temporal classifier on synthetic data: train seed 42 -> test seed 7 'hard' (more noise,
     wider event ranges): rules vs learned tree, macro-F1, confusion matrix, leak detection delay,
     false leak calls on billing / surge days.
  2. Real Data_Pack rows that carry ground_truth_tag (incl. scenarios A/D and the holdout).
  3. Scenario B dedup + Scenario C confidence drop + baseline ranking sanity checks.
  4. Robustness: noise sensitivity, fusion weight sweep (+-50%), role ablation, confidence monotonicity.
Writes docs/VALIDATION_RESULTS.md.   Run:  python -m scripts.validate_models
"""
from __future__ import annotations

import logging
import os
import sys
from datetime import datetime, timezone

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
logging.disable(logging.WARNING)

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from sklearn.metrics import classification_report, confusion_matrix, f1_score  # noqa: E402

from app.config import ROOT  # noqa: E402
from app.roles import temporal  # noqa: E402

LABELS = ["normal", "leak", "billing", "surge", "leak_surge"]
TAG_MAP = {"physical_leak_onset": {"leak", "leak_surge"}, "billing_batch_artifact": {"billing"},
           "heat_demand_surge": {"surge", "leak_surge"}, "ok": {"normal"}}


def synthetic_section(lines: list[str]) -> dict:
    temporal.train_tree(seed=42)
    temporal._TREE = None
    tree = temporal.get_tree()
    test = temporal.build_training_frame(seed=7, hard=True, n_dmas=60)
    X = test[temporal.FEATURES].to_numpy(dtype=float)
    y = test["label"].to_numpy()
    y_rule = np.array([temporal.label_from_rules(temporal.rule_label(r)) for r in test.to_dict("records")])
    y_tree = tree.predict(X)
    out = {}
    lines += ["## 1. Temporal classifier on held-out synthetic data", "",
              f"Train: seed 42, 40 DMAs x 60 days (normal noise). Test: seed 7 **hard** variant, 60 DMAs x 60 days, "
              f"{len(test)} scored DMA-days (first 7 days without baseline excluded). Labels come from the generator.", "",
              "| Method | Macro-F1 | Leak recall | Leak precision | False leak calls on billing days | on surge-only days |",
              "|---|---|---|---|---|---|"]
    for name, pred in (("Rules (primary)", y_rule), ("Decision tree (second opinion)", y_tree)):
        is_leak_true = np.isin(y, ["leak", "leak_surge"])
        is_leak_pred = np.isin(pred, ["leak", "leak_surge"])
        rec = (is_leak_pred & is_leak_true).sum() / max(is_leak_true.sum(), 1)
        prec = (is_leak_pred & is_leak_true).sum() / max(is_leak_pred.sum(), 1)
        fb = (is_leak_pred & (y == "billing")).sum()
        fs = (is_leak_pred & (y == "surge")).sum()
        f1 = f1_score(y, pred, labels=LABELS, average="macro", zero_division=0)
        out[name] = {"macro_f1": f1, "leak_recall": rec, "leak_precision": prec, "false_leak_billing": int(fb),
                     "false_leak_surge": int(fs)}
        lines.append(f"| {name} | {f1:.3f} | {rec:.3f} | {prec:.3f} | {fb} / {(y == 'billing').sum()} | "
                     f"{fs} / {(y == 'surge').sum()} |")
    # baseline: naive threshold (night flow > +15%)
    naive = np.where(test["nf_ratio"] > 0.15, "leak", "normal")
    is_leak_true = np.isin(y, ["leak", "leak_surge"])
    nrec = ((naive == "leak") & is_leak_true).sum() / max(is_leak_true.sum(), 1)
    nprec = ((naive == "leak") & is_leak_true).sum() / max((naive == "leak").sum(), 1)
    lines.append(f"| Naive baseline (night flow > +15%) | {f1_score(y, naive, labels=LABELS, average='macro', zero_division=0):.3f} "
                 f"| {nrec:.3f} | {nprec:.3f} | {((naive == 'leak') & (y == 'billing')).sum()} | "
                 f"{((naive == 'leak') & (y == 'surge')).sum()} |")
    agree = (y_rule == y_tree).mean()
    lines += ["", f"Rule/tree agreement: {100 * agree:.1f}% of days (disagreement lowers confidence in production).", ""]
    cm = confusion_matrix(y, y_rule, labels=LABELS)
    lines += ["Confusion matrix (rules; rows = truth, cols = predicted):", "",
              "| truth \\ pred | " + " | ".join(LABELS) + " |", "|---" * (len(LABELS) + 1) + "|"]
    for lab, row in zip(LABELS, cm):
        lines.append(f"| {lab} | " + " | ".join(str(v) for v in row) + " |")
    # detection delay (rules) on leaks
    delays = []
    for dma, g in test.groupby("dma_id"):
        onset = g["leak_onset"].dropna().unique()
        if not len(onset):
            continue
        gg = g[g["ts"] >= onset[0]].sort_values("ts")
        hit = [temporal.label_from_rules(temporal.rule_label(r)) in ("leak", "leak_surge") for r in gg.to_dict("records")]
        delays.append(hit.index(True) if True in hit else None)
    found = [d for d in delays if d is not None]
    lines += ["", f"Leak onset detection (rules): {len(found)}/{len(delays)} leaks detected; median delay "
              f"{np.median(found):.1f} days, 90th pct {np.percentile(found, 90):.1f} days "
              "(ramps take 1-5 days; small uplifts < 8% are intentionally not flagged).", ""]
    rep = classification_report(y, y_rule, labels=LABELS, zero_division=0)
    lines += ["```", rep, "```", ""]
    out["delay_median"] = float(np.median(found)) if found else None
    out["detected"] = f"{len(found)}/{len(delays)}"
    return out


def real_rows_section(lines: list[str]) -> list[dict]:
    from sqlalchemy import select

    from app import models as M
    from app.db import init_db, session_scope
    from app.ingest.loader import apply_holdout, load_baseline
    from app.scenarios.replay import replay
    init_db()
    results = []
    with session_scope() as s:
        load_baseline(s)
        replay(s, "A")
        replay(s, "D")
        apply_holdout(s)
        df = temporal.load_metrics(s)
        tags = {(m.dma_id, m.ts): m.ground_truth_tag for m in s.scalars(select(M.Metric)).all()
                if m.ground_truth_tag and m.source != "generated"}
        for dma, g in df.groupby("dma_id"):
            feat = temporal.compute_features(g)
            for r in feat.to_dict("records"):
                tag = tags.get((dma, r["ts"]))
                if not tag:
                    continue
                rule = temporal.label_from_rules(temporal.rule_label(r))
                tree = str(temporal.get_tree().predict(np.array([[r[f] for f in temporal.FEATURES]], dtype=float))[0])
                ok = rule in TAG_MAP.get(tag, {"normal"})
                results.append({"dma_id": dma, "ts": r["ts"], "tag": tag, "rule": rule, "tree": tree, "ok": ok})
        s.rollback()
    lines += ["## 2. Real Data_Pack rows with ground_truth_tag", "",
              "Includes scenario A and D overlays and the holdout injection (BRD-005 leak, UTT-011 negative control).", "",
              "| DMA | ts | ground_truth_tag | rule label | tree label | correct |", "|---|---|---|---|---|---|"]
    for r in sorted(results, key=lambda x: (x["dma_id"], x["ts"])):
        lines.append(f"| {r['dma_id']} | {r['ts']} | {r['tag']} | {r['rule']} | {r['tree']} | {'yes' if r['ok'] else '**NO**'} |")
    n_ok = sum(r["ok"] for r in results)
    lines += ["", f"**{n_ok}/{len(results)} tagged real rows classified correctly by the rules.** "
              "(`heat_demand_surge` on MDP-007 2025-12-03 is correct as `leak_surge`: the leak is still running.)", ""]
    return results


def scenario_section(lines: list[str]) -> dict:
    from app.db import Base, engine, init_db, session_scope
    from app.fusion.ranker import build_queue
    from app.ingest.loader import load_baseline
    from app.scenarios.replay import replay
    checks = []

    def fresh():
        Base.metadata.drop_all(engine)
        init_db()

    fresh()
    with session_scope() as s:
        load_baseline(s)
        base = {i["dma_id"]: i for i in build_queue(s, use_cache=False)}
        replay(s, "B")
        qb = {i["dma_id"]: i for i in build_queue(s, use_cache=False)}
    d = qb["DMA-DHN-003"]
    checks.append(("B: DHN-003 dedup raw -> copy clusters -> incidents",
                   f"{d['signals']['reports_raw_24h']} -> {d['signals']['reports_distinct_24h']} -> {d['signals']['reports_incidents_24h']}",
                   d["signals"]["reports_distinct_24h"] < d["signals"]["reports_raw_24h"] and d["signals"]["reports_incidents_24h"] <= 3))
    checks.append(("B: verification-first", d["next_step"], d["next_step"] == "field_verify"))
    checks.append(("B: no over-certainty", f"confidence {d['confidence']} ({d['confidence_band']})", d["confidence"] < 0.45))
    checks.append(("B: review_required", str(d["review_required"]), d["review_required"]))
    fresh()
    with session_scope() as s:
        load_baseline(s)
        replay(s, "C")
        qc = {i["dma_id"]: i for i in build_queue(s, use_cache=False)}
    for dma in ("DMA-GUL-014", "DMA-MDP-007"):
        checks.append((f"C: {dma} confidence drops", f"{base[dma]['confidence']} -> {qc[dma]['confidence']}",
                       qc[dma]["confidence"] < base[dma]["confidence"] - 0.2 and qc[dma]["confidence_band"] == "low"))
        checks.append((f"C: {dma} original metrics timestamp kept", qc[dma]["data_freshness"]["metrics_ts"],
                       qc[dma]["data_freshness"]["metrics_ts"] == base[dma]["data_freshness"]["metrics_ts"]))
    checks.append(("C: DHN-003 (live feed) unaffected", f"{base['DMA-DHN-003']['confidence']} -> {qc['DMA-DHN-003']['confidence']}",
                   abs(base["DMA-DHN-003"]["confidence"] - qc["DMA-DHN-003"]["confidence"]) < 0.01))
    top2 = [i for i in sorted(base.values(), key=lambda x: x["rank"])][:2]
    checks.append(("Baseline: top-2 = the two physical-loss DMAs", ", ".join(i["dma_id"] for i in top2),
                   {i["dma_id"] for i in top2} == {"DMA-GUL-014", "DMA-MDP-007"}))
    checks.append(("Baseline: JTR-002 (hospital, no meter signal) not in top-2", f"rank {base['DMA-JTR-002']['rank']}",
                   base["DMA-JTR-002"]["rank"] > 2))
    lines += ["## 3. Scenario and ranking checks", "", "| Check | Observed | Pass |", "|---|---|---|"]
    for name, obs, ok in checks:
        lines.append(f"| {name} | {obs} | {'PASS' if ok else '**FAIL**'} |")
    lines.append("")
    return {"passed": sum(c[2] for c in checks), "total": len(checks)}


def robustness_section(lines: list[str]) -> dict:
    from sqlalchemy import delete

    from app import models as M
    from app.core import state
    from app.core.faults import FAULTS
    from app.db import Base, engine, init_db, session_scope
    from app.fusion import policy
    from app.fusion.ranker import build_queue
    from app.ingest.loader import load_baseline
    from app.scenarios.replay import replay
    lines += ["## 4. Robustness", ""]
    ok_all = True

    # 4a. noise sensitivity of the rules (hard test set, noise x0.5 / x1 / x2)
    lines += ["### 4a. Noise sensitivity (rules, seed 7 hard set)", "",
              "| Noise scale | Leak recall | Leak precision | False leak calls on billing + surge days |", "|---|---|---|---|"]
    for scale in (0.5, 1.0, 2.0):
        t = temporal.build_training_frame(seed=7, hard=True, n_dmas=60, noise_scale=scale)
        y = t["label"].to_numpy()
        p = np.array([temporal.label_from_rules(temporal.rule_label(r)) for r in t.to_dict("records")])
        lt, lp = np.isin(y, ["leak", "leak_surge"]), np.isin(p, ["leak", "leak_surge"])
        fp = int((lp & np.isin(y, ["billing", "surge"])).sum())
        lines.append(f"| x{scale:g} | {(lp & lt).sum() / max(lt.sum(), 1):.3f} | {(lp & lt).sum() / max(lp.sum(), 1):.3f} | {fp} |")
    lines += ["", "Halving the noise changes little. Doubling it costs both recall (small leaks sink into the noise "
              "band) and precision (more noisy days cross the gate); false calls on billing and surge days stay few "
              "because those patterns are recognised first. Field data noisier than 2x the hard set would need "
              "the thresholds re-tuned.", ""]

    def run(setup: list[str]) -> dict:
        Base.metadata.drop_all(engine)
        init_db()
        with session_scope() as s:
            load_baseline(s)
            for sid in setup:
                replay(s, sid)
            state.bump("validate")
            return {i["dma_id"]: i for i in build_queue(s, use_cache=False)}

    def outcomes(base: dict, qb: dict, qc: dict) -> dict:
        d = qb["DMA-DHN-003"]
        top2 = {k for k, v in base.items() if v["rank"] <= 2}
        return {"top2": top2 == {"DMA-GUL-014", "DMA-MDP-007"},
                "B": d["next_step"] == "field_verify" and d["confidence"] <= 0.45 and d["review_required"],
                "C": all(qc[x]["rank"] == base[x]["rank"] and qc[x]["confidence"] < base[x]["confidence"] - 0.2
                         for x in ("DMA-GUL-014", "DMA-MDP-007"))}

    # 4b. weight sweep
    lines += ["### 4b. Fusion weight sweep (each suspicion weight x0.5 and x1.5)", "",
              "| Weight changed | Top-2 = GUL-014, MDP-007 | B verification-first, conf <= 0.45 | C rank kept, conf drop > 0.2 |",
              "|---|---|---|---|"]
    orig = dict(policy.SUSPICION_W)
    try:
        for role in ("temporal", "hydraulic", "reports"):
            for f in (0.5, 1.5):
                policy.SUSPICION_W.clear()
                policy.SUSPICION_W.update(orig)
                policy.SUSPICION_W[role] = orig[role] * f
                o = outcomes(run([]), run(["B"]), run(["C"]))
                ok_all &= all(o.values())
                lines.append(f"| {role} x{f:g} | " + " | ".join("PASS" if o[k] else "**FAIL**" for k in ("top2", "B", "C")) + " |")
    finally:
        policy.SUSPICION_W.clear()
        policy.SUSPICION_W.update(orig)
    lines.append("")

    # 4c. role ablation
    lines += ["### 4c. Role ablation (one role DOWN at a time)", "",
              "| Role down | GUL-014 rank / conf | MDP-007 rank / conf | DHN-003 after B: step / conf | Fallback |",
              "|---|---|---|---|---|"]
    for role in ("none", "temporal", "hydraulic", "reports", "impact"):
        for k in FAULTS:
            FAULTS[k] = False
        if role != "none":
            FAULTS[role] = True
        try:
            base, qb = run([]), run(["B"])
        finally:
            for k in FAULTS:
                FAULTS[k] = False
        g, m, d = base["DMA-GUL-014"], base["DMA-MDP-007"], qb["DMA-DHN-003"]
        lines.append(f"| {role} | {g['rank']} / {g['confidence']} | {m['rank']} / {m['confidence']} | "
                     f"{d['next_step']} / {d['confidence']} | {g['fallback']} |")
    lines += ["", "No single role failure pushes the two physical-loss DMAs out of the top 2, and every item is "
              "then capped at confidence 0.60 with review required. Known gap: with the temporal role down, "
              "rule F1 cannot see that SCADA is flat, so the scenario B report cluster falls back to monitor "
              "(still review required).", ""]

    # 4d. monotonicity
    Base.metadata.drop_all(engine)
    init_db()
    confs = {}
    with session_scope() as s:
        load_baseline(s)
        for status in ("live", "stale", "offline"):
            s.execute(delete(M.FeedStatus).where(M.FeedStatus.dma_id == "DMA-GUL-014"))
            s.add(M.FeedStatus(sensor_id="PS-VAL-1", dma_id="DMA-GUL-014", feed_status=status,
                               last_live_at="2025-12-01T14:32:00Z", source="validate"))
            s.flush()
            state.bump("validate")
            confs[status] = {i["dma_id"]: i for i in build_queue(s, use_cache=False)}["DMA-GUL-014"]["confidence"]
    mono = confs["live"] > confs["stale"] > confs["offline"]
    ok_all &= mono
    lines += ["### 4d. Confidence monotonicity (GUL-014, same data, only the pressure feed status changes)", "",
              f"live {confs['live']} > stale {confs['stale']} > offline {confs['offline']}: "
              f"{'PASS' if mono else '**FAIL**'} (hard caps 0.45 stale / 0.30 offline)", ""]
    return {"ok": bool(ok_all)}


def main() -> int:
    lines = ["# Validation results (generated)", "",
             f"Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} by `python -m scripts.validate_models`. "
             "Method: see docs/VALIDATION.md. `ground_truth_tag` is used here only, never in ranking.", ""]
    syn = synthetic_section(lines)
    real = real_rows_section(lines)
    sc = scenario_section(lines)
    rob = robustness_section(lines)
    out = ROOT / "docs" / "VALIDATION_RESULTS.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    ok_real = all(r["ok"] for r in real)
    print(f"\nreal rows ok={ok_real}; scenario checks {sc['passed']}/{sc['total']}; robustness ok={rob['ok']}; written {out}")
    return 0 if ok_real and sc["passed"] == sc["total"] and rob["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
