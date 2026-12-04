"""ROLE 1 - Temporal / NRW anomaly.

Per DMA-day features against the DMA's OWN trailing 28-day robust baseline (median / MAD,
current day excluded, billing/stale/estimated days excluded):
    nf_ratio, nf_z, loss_z, cons_z, inflow_z, day-over-day deltas, CUSUM on night-flow z.
Pattern labelling = transparent rules (primary) + a shallow DecisionTree trained on the labelled
synthetic dataset (second opinion). Disagreement lowers confidence.
ground_truth_tag is NEVER read here.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

import joblib
import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as M
from app.config import BASELINE_WINDOW_DAYS, MODEL_DIR
from app.roles.base import RoleResult, clip01
from app.timeutil import hours_between, is_midnight

log = logging.getLogger("nrw.role.temporal")

EXCLUDE_FROM_BASELINE = {"billing_batch", "stale", "estimated"}
FEATURES = ["nf_ratio", "nf_z", "loss_z", "cons_z", "inflow_z", "d_cons_pct", "d_inflow_pct",
            "d_nf_pct", "loss_neg", "flag_billing"]          # learned tree: same-day features only
ALL_FEATURES = FEATURES + ["cusum"]                         # rules also use the CUSUM state
CUSUM_K, CUSUM_H = 0.5, 5.0
NF_Z_FLOOR = 0.03                      # minimum night-flow z scale, as a share of the median
TREE_PATH = MODEL_DIR / "temporal_tree.joblib"


# ------------------------------------------------------------------------------------------
# Feature engineering (shared by live scoring, training and validation)
# ------------------------------------------------------------------------------------------
def _robust(values: np.ndarray, floor: float) -> tuple[float, float]:
    med = float(np.median(values))
    mad = float(np.median(np.abs(values - med))) * 1.4826
    return med, max(mad, floor)


def compute_features(df: pd.DataFrame) -> pd.DataFrame:
    """df: rows of ONE dma with columns ts, metered_consumption_kl, night_flow_kl_h, inflow_kl, flags.
    Returns a copy with feature columns. Rows lacking 7+ baseline days get NaN features."""
    df = df.sort_values("ts").reset_index(drop=True).copy()
    df["day"] = df["ts"].str[:10]
    df["daily"] = df["ts"].map(is_midnight)
    df["loss"] = df["inflow_kl"] - df["metered_consumption_kl"]
    flags = df["flags"].fillna("ok")
    df["flag_billing"] = flags.str.contains("billing_batch").astype(int)
    usable = (df["daily"] & ~flags.map(lambda f: bool(set(f.split("|")) & EXCLUDE_FROM_BASELINE))).to_numpy()
    daily = df["daily"].to_numpy()
    not_billing = (df["flag_billing"] == 0).to_numpy()
    days = pd.to_datetime(df["day"]).to_numpy().astype("datetime64[D]").astype(np.int64)  # integer day numbers
    cols = {c: [] for c in ALL_FEATURES + ["nf_base", "loss_base", "cons_base", "inflow_base", "n_base", "gen_share"]}
    src = df["source"] if "source" in df else pd.Series(["?"] * len(df))
    cusum, run_start, run_starts = 0.0, None, []
    freeze_day, freeze_label, frozen = None, None, []          # baseline freeze while a CUSUM drift alarm is active
    for i in range(len(df)):
        anchor = min(days[i], freeze_day) if freeze_day is not None else days[i]
        lo = anchor - BASELINE_WINDOW_DAYS
        mask = usable & (days < anchor) & (days >= lo)
        b = df[mask]
        prev = df[daily & not_billing & (days < days[i])].tail(1)
        if len(b) < 7:
            for c in cols:
                cols[c].append(np.nan)
            run_starts.append(None)
            frozen.append(None)
            continue
        frozen.append(freeze_label if freeze_day is not None and freeze_day < days[i] else None)
        # 3% scale floor: smooth (synthetic) baselines would otherwise turn tiny wiggles into large z-scores
        nf_m, nf_s = _robust(b["night_flow_kl_h"].to_numpy(), max(NF_Z_FLOOR * b["night_flow_kl_h"].median(), 0.05))
        c_m, c_s = _robust(b["metered_consumption_kl"].to_numpy(), 0.01 * b["metered_consumption_kl"].median())
        i_m, i_s = _robust(b["inflow_kl"].to_numpy(), 0.01 * b["inflow_kl"].median())
        l_m, l_s = _robust(b["loss"].to_numpy(), max(0.05 * abs(b["loss"].median()), 0.01 * c_m, 1.0))
        r = df.iloc[i]
        nf_z = (r.night_flow_kl_h - nf_m) / nf_s
        cols["nf_ratio"].append(r.night_flow_kl_h / nf_m - 1 if nf_m else 0.0)
        cols["nf_z"].append(nf_z)
        cols["loss_z"].append((r.loss - l_m) / l_s)
        cols["cons_z"].append((r.metered_consumption_kl - c_m) / c_s)
        cols["inflow_z"].append((r.inflow_kl - i_m) / i_s)
        if len(prev):
            p = prev.iloc[0]
            cols["d_cons_pct"].append(r.metered_consumption_kl / p.metered_consumption_kl - 1)
            cols["d_inflow_pct"].append(r.inflow_kl / p.inflow_kl - 1)
            cols["d_nf_pct"].append(r.night_flow_kl_h / p.night_flow_kl_h - 1)
        else:
            cols["d_cons_pct"].append(0.0); cols["d_inflow_pct"].append(0.0); cols["d_nf_pct"].append(0.0)
        cols["loss_neg"].append(int(r.loss < 0))
        cols["flag_billing"].append(int(r.flag_billing))
        cols["nf_base"].append(nf_m); cols["loss_base"].append(l_m)
        cols["cons_base"].append(c_m); cols["inflow_base"].append(i_m)
        cols["n_base"].append(len(b))
        cols["gen_share"].append(float((src.to_numpy()[mask] == "generated").mean()))
        # CUSUM on daily rows only (intraday point checks do not advance it)
        if r.daily and not r.flag_billing:
            z = float(np.clip(nf_z, -3, 8))
            new = max(0.0, cusum + z - CUSUM_K)
            if new == 0.0:
                run_start = None
            elif run_start is None and z >= 2:   # first clearly elevated day of the drift run
                run_start = r.day
            cusum = new
            # freeze the baseline at the drift onset so a long leak is not absorbed into "normal";
            # released when the CUSUM returns to zero (e.g. after a repair)
            if cusum >= CUSUM_H and run_start is not None and freeze_day is None:
                freeze_day = int(days[np.argmax(df["day"].to_numpy() == run_start)])
                freeze_label = run_start
            elif cusum == 0.0:
                freeze_day, freeze_label = None, None
        run_starts.append(run_start)
        cols["cusum"].append(cusum)
    for c, v in cols.items():
        df[c] = v
    df["cusum_run_start"] = run_starts
    df["baseline_frozen_since"] = frozen
    return df


def rule_label(f: dict) -> dict:
    """Transparent pattern rules. Returns booleans leak / billing / surge."""
    if f.get("nf_z") is None or np.isnan(f["nf_z"]):
        return {"leak": False, "billing": False, "surge": False, "insufficient": True}
    billing = bool(f["flag_billing"]) or (f["loss_z"] <= -4 and f["cons_z"] >= 3 and abs(f["inflow_z"]) < 3)
    leak = (not billing) and f["nf_ratio"] >= 0.08 and (
        (f["nf_z"] >= 3 and f["loss_z"] >= 2) or f["cusum"] >= CUSUM_H)
    d_c, d_i, d_n = f["d_cons_pct"], f["d_inflow_pct"], f["d_nf_pct"]
    co_move = d_c >= 0.03 and d_i >= 0.03 and 0.6 <= d_i / d_c <= 2.5 and f["cons_z"] >= 2
    surge = (not billing) and ((co_move and abs(d_n) < 0.03) or
                               (f["cons_z"] >= 3 and f["inflow_z"] >= 3 and f["loss_z"] < 2 and f["nf_z"] < 2))
    return {"leak": bool(leak), "billing": bool(billing), "surge": bool(surge), "insufficient": False}


def label_from_rules(r: dict) -> str:
    if r.get("insufficient"):
        return "normal"
    if r["billing"]:
        return "billing"
    if r["leak"] and r["surge"]:
        return "leak_surge"
    return "leak" if r["leak"] else "surge" if r["surge"] else "normal"


# ------------------------------------------------------------------------------------------
# Learned second opinion
# ------------------------------------------------------------------------------------------
_TREE = None


def build_training_frame(seed: int, hard: bool = False, n_dmas: int = 40, noise_scale: float = 1.0) -> pd.DataFrame:
    from app.ingest.generator import synth_eval_dataset
    raw = synth_eval_dataset(seed=seed, hard=hard, n_dmas=n_dmas, noise_scale=noise_scale)
    raw["source"] = "synthetic"
    frames = [compute_features(g) for _, g in raw.groupby("dma_id")]
    feat = pd.concat(frames, ignore_index=True)
    return feat.dropna(subset=["nf_z"])


def train_tree(seed: int = 42):
    from sklearn.tree import DecisionTreeClassifier
    feat = build_training_frame(seed)
    clf = DecisionTreeClassifier(max_depth=5, min_samples_leaf=5, class_weight="balanced", random_state=0)
    clf.fit(feat[FEATURES].to_numpy(), feat["label"].to_numpy())
    TREE_PATH.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump({"model": clf, "features": FEATURES, "train_seed": seed, "n_rows": len(feat)}, TREE_PATH)
    return clf


def get_tree():
    global _TREE
    if _TREE is None:
        try:
            _TREE = joblib.load(TREE_PATH)["model"] if TREE_PATH.exists() else train_tree()
        except Exception:  # corrupt/incompatible artefact -> retrain
            log.exception("tree_load_failed_retraining")
            _TREE = train_tree()
    return _TREE


# ------------------------------------------------------------------------------------------
# Live role
# ------------------------------------------------------------------------------------------
def load_metrics(session: Session) -> pd.DataFrame:
    rows = session.execute(select(M.Metric.id, M.Metric.dma_id, M.Metric.ts, M.Metric.metered_consumption_kl,
                                  M.Metric.night_flow_kl_h, M.Metric.inflow_kl, M.Metric.flags,
                                  M.Metric.source)).all()
    df = pd.DataFrame(rows, columns=["id", "dma_id", "ts", "metered_consumption_kl", "night_flow_kl_h",
                                     "inflow_kl", "flags", "source"])
    # one row per (dma, ts): the most recently ingested wins
    return df.sort_values("id").drop_duplicates(["dma_id", "ts"], keep="last")


@dataclass
class _Ctx:
    as_of: str
    overlays: dict  # dma_id -> list[(applies_at, flags)]


def run(session: Session, dma_ids: list[str], as_of: str) -> dict[str, RoleResult]:
    df = load_metrics(session)
    df = df[df["ts"] <= as_of]
    overlays: dict[str, list] = {}
    for o in session.scalars(select(M.FlagOverlay).where(M.FlagOverlay.applies_at <= as_of)).all():
        overlays.setdefault(o.dma_id, []).append((o.applies_at, o.flags))
    tree = get_tree()
    out: dict[str, RoleResult] = {}
    for dma_id in dma_ids:
        g = df[df["dma_id"] == dma_id]
        if g.empty:
            out[dma_id] = RoleResult(score=None, confidence=0.0, status="no_data",
                                     caveats=["No metric rows for this DMA"])
            continue
        feat = compute_features(g)
        out[dma_id] = _score_dma(feat, tree, _Ctx(as_of, overlays.get(dma_id, [])))
    return out


def _score_dma(feat: pd.DataFrame, tree, ctx: _Ctx) -> RoleResult:
    last = feat.iloc[-1].to_dict()
    res = RoleResult()
    flags = set(str(last["flags"]).split("|"))
    for _, ov_flags in ctx.overlays:
        flags |= set(ov_flags.split("|"))
    if len(flags) > 1:
        flags.discard("ok")
    res.extra["metrics_ts"] = last["ts"]
    res.extra["metrics_flags"] = sorted(flags) or ["ok"]
    res.extra["series"] = feat  # for the detail page / validation
    if np.isnan(last.get("nf_z", np.nan)):
        res.score, res.confidence, res.status = 0.0, 0.2, "degraded"
        res.caveats.append("Fewer than 7 baseline days: temporal role cannot judge this DMA")
        return res

    rules = rule_label(last)
    rule_lbl = label_from_rules(rules)
    tree_lbl = str(tree.predict(np.array([[last[f] for f in FEATURES]], dtype=float))[0])
    res.extra.update(rule_label=rule_lbl, tree_label=tree_lbl, features={f: float(last[f]) for f in ALL_FEATURES})

    nf, nf_b = last["night_flow_kl_h"], last["nf_base"]
    loss, loss_b = last["loss"], last["loss_base"]
    pct = 100 * last["nf_ratio"]
    res.signals = {
        "night_flow_kl_h": round(nf, 2), "night_flow_baseline_kl_h": round(nf_b, 2),
        "night_flow_uplift_pct": round(pct, 1), "apparent_loss_kl": round(loss, 1),
        "apparent_loss_baseline_kl": round(loss_b, 1),
    }
    ts_label = last["ts"][:10] + ("" if is_midnight(last["ts"]) else f" {last['ts'][11:16]}Z point check")

    # ---- patterns + evidence --------------------------------------------------------------
    if rules["billing"]:
        res.patterns.append("billing_artifact")
        res.evidence.append(
            f"{ts_label}: apparent loss {loss:.0f} kL/day (baseline {loss_b:.0f}) while inflow moved "
            f"{100 * (last['inflow_kl'] / last['inflow_base'] - 1):+.1f}% -> billing-batch signature, not physical loss")
    if rules["leak"]:
        res.patterns.append("night_flow_uplift")
        res.evidence.append(f"Night flow {nf:.1f} kL/h vs {BASELINE_WINDOW_DAYS}d baseline {nf_b:.1f} ({pct:+.0f}%)")
        if last["loss_z"] >= 2:
            res.patterns.append("apparent_loss_widening")
            res.evidence.append(f"Apparent loss {loss:.0f} kL/day vs baseline {loss_b:.0f} kL/day")
        if last["cusum"] >= CUSUM_H and last.get("cusum_run_start"):
            res.evidence.append(f"CUSUM night-flow drift alarm (S={last['cusum']:.0f} > {CUSUM_H:.0f}); "
                                f"elevated since {last['cusum_run_start']}")
        if last.get("baseline_frozen_since"):
            res.evidence.append(f"Baseline frozen at drift onset {last['baseline_frozen_since']}: the ongoing "
                                f"uplift is not absorbed into 'normal'")
    if rules["surge"]:
        res.patterns.append("demand_surge")
        res.evidence.append(
            f"Consumption {100 * last['d_cons_pct']:+.1f}% and inflow {100 * last['d_inflow_pct']:+.1f}% rose together "
            f"with night flow {100 * last['d_nf_pct']:+.1f}% -> demand surge (e.g. heat), not a loss signal")
    if not (rules["leak"] or rules["billing"] or rules["surge"]):
        res.evidence.append(f"Night flow {nf:.1f} kL/h vs baseline {nf_b:.1f} ({pct:+.0f}%); "
                            f"apparent loss {loss:.0f} vs {loss_b:.0f} kL/day: within normal range")

    # recent history (last 3 daily rows before the latest): billing / surge context
    recent = feat[(feat["daily"]) & (feat["ts"] < last["ts"])].tail(3)
    for _, r in recent.iterrows():
        if np.isnan(r["nf_z"]):
            continue
        rl = rule_label(r.to_dict())
        if rl["billing"] and "billing_artifact" not in res.patterns:
            res.patterns.append("billing_artifact")
            res.evidence.append(f"Billing batch on {r['day']} (apparent loss {r['loss']:.0f} kL) "
                                f"recognised as artifact and excluded from baseline")
        if rl["surge"] and "demand_surge" not in res.patterns:
            res.extra["recent_surge"] = r["day"]
            res.evidence.append(f"Demand surge on {r['day']} (consumption {100 * r['d_cons_pct']:+.1f}%, "
                                f"night flow flat) preceded current readings")
    res.extra["leak"] = rules["leak"]
    res.extra["billing"] = rules["billing"]
    res.extra["surge"] = rules["surge"]
    res.extra["inflow_kl"] = last["inflow_kl"]

    # ---- score: suspicion of PHYSICAL loss ----------------------------------------------
    if rules["leak"]:
        res.score = clip01(0.5 + 0.25 * min(last["nf_ratio"] / 0.3, 1) + 0.25 * min(max(last["loss_z"], 0) / 10, 1))
    elif rules["billing"]:
        res.score = 0.05
    else:
        res.score = clip01(0.15 * max(last["nf_z"], 0) / 3)
        res.score = min(res.score, 0.35)

    # ---- confidence ---------------------------------------------------------------------
    conf = 0.9
    agree = (tree_lbl == rule_lbl) or (rule_lbl in ("leak", "leak_surge") and tree_lbl in ("leak", "leak_surge"))
    if not agree:
        conf *= 0.8
        res.caveats.append(f"Rule label '{rule_lbl}' and learned tree '{tree_lbl}' disagree")
    res.extra["gen_share"] = float(last["gen_share"])
    if last["gen_share"] > 0.75:
        conf *= 0.9
        res.caveats.append(f"Baseline is {100 * last['gen_share']:.0f}% generated history (see data note)")
    age_h = hours_between(last["ts"], ctx.as_of) - (24 if is_midnight(last["ts"]) else 0)
    if age_h > 36:
        conf *= 0.7
        res.caveats.append(f"Latest metrics are {age_h:.0f} h old")
    if "stale" in flags:
        conf *= 0.55
        res.status = "degraded"
        res.patterns.append("stale_data")
        when = ", ".join(a for a, _ in ctx.overlays) or last["ts"]
        res.caveats.append(f"Metrics flagged stale (from {when}); showing last known readings observed {last['ts']}")
    if "estimated" in flags:
        conf *= 0.8
        res.caveats.append("Metrics flagged estimated")
    res.confidence = round(clip01(conf), 3)
    return res
