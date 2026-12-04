"""FUSION POLICY (fusion-v1.1): combines the four roles, resolves conflicts, emits
priority_score, confidence, review_required, next step, alternatives and human decisions.

Conflict rules (each one is visible in `conflicts` and logged):
  F1 reports high + SCADA flat      -> verification-first, report-driven suspicion, conf <= 0.40,
                                       hydraulic confidence halved
  F2 billing artifact (current day) -> physical-loss suspicion suppressed, desk review, conf <= 0.55
  F3 open suspected-leak WO + flat  -> DMA water-balance review before dispatch
  F4 stale / offline feeds          -> confidence x0.8 / x0.7, review required, rank uses last-known data
  F5 role down                      -> fuse remaining roles, conf <= 0.60, gap surfaced
  F6 strong single-source signal    -> meter-only leak call: review required, named in caveats
  F7 baseline mostly generated      -> > 75% of the temporal baseline is generated history: conf <= 0.69
                                       (never "high" on data we made up ourselves)
Hard caps: pressure feed stale -> conf <= 0.45, offline -> conf <= 0.30 (live > stale > offline, always).
Degraded mode freezes the rank (last-known data, `data_freshness.rank_frozen_at`) instead of shrinking it.
Every item carries `rules_fired` and an additive `ledger` whose parts sum to the suspicion score.
Wording is deliberately cautious: "suspected loss", "needs verification", "unusual pattern".
"""
from __future__ import annotations

from app.config import BAND_HIGH, BAND_MEDIUM, MODEL_VERSION, POLICY_VERSION, REVIEW_THRESHOLD
from app.roles.base import RoleResult, clip01

ROLES = ("temporal", "hydraulic", "reports", "impact")
SUSPICION_W = {"temporal": 0.5, "hydraulic": 0.25, "reports": 0.25}
CONF_W = {"temporal": 0.4, "hydraulic": 0.2, "reports": 0.2, "impact": 0.2}
CORROBORATION_BONUS = 0.05
CAP_FEED_STALE = 0.45
CAP_FEED_OFFLINE = 0.30
GENERATED_SHARE_LIMIT = 0.75
CAP_GENERATED = 0.69          # just below BAND_HIGH (0.70): at most "medium"

NEXT_STEP_LABEL = {
    "acoustic_verify": "Acoustic crew: verify suspected leak before any excavation",
    "field_verify": "Verification first: call back reporters / ward check before committing a crew",
    "meter_audit_review": "Desk review with billing & meter team: confirm data artifact (no field crew)",
    "dma_review": "NRW analyst: DMA water-balance review before any dispatch",
    "monitor": "Monitor: no action beyond routine watch",
}


def band(conf: float) -> str:
    return "high" if conf >= BAND_HIGH else "medium" if conf >= BAND_MEDIUM else "low"


def _dedupe(items: list[str]) -> list[str]:
    seen, out = set(), []
    for x in items:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def fuse(dma: dict, roles: dict[str, RoleResult | None], down: set[str], work_orders: list[dict], as_of: str) -> dict:
    t, h, r, i = (roles.get(k) for k in ROLES)
    factors = {k: (None if k in down or roles.get(k) is None else roles[k].score) for k in ROLES}
    role_status = {k: ("down" if k in down else (roles[k].status if roles.get(k) else "down")) for k in ROLES}
    role_conf = {k: (roles[k].confidence if factors[k] is not None else None) for k in ROLES}

    patterns: list[str] = []
    evidence: list[str] = []
    caveats: list[str] = []
    conflicts: list[str] = []
    for k in ("temporal", "reports", "hydraulic", "impact"):
        if roles.get(k) and k not in down:
            patterns += roles[k].patterns
            evidence += roles[k].evidence
            caveats += roles[k].caveats

    t_sc, h_sc, r_sc = factors["temporal"], factors["hydraulic"] or 0.0, factors["reports"] or 0.0
    leak = bool(t and "temporal" not in down and t.extra.get("leak"))
    billing_now = bool(t and "temporal" not in down and t.extra.get("billing"))
    billing_recent = "billing_artifact" in patterns
    surge = "demand_surge" in patterns
    stale = "stale_data" in patterns
    feed = (h.extra.get("feed") if h else None) or {"status": "unknown", "last_live": None, "delay_min": None}
    open_leak_wos = [w for w in work_orders if w["type"] == "suspected_leak" and w["status"] != "closed"]
    rs = r.signals if r and "reports" not in down else {}

    # ---- suspicion of physical loss --------------------------------------------------------
    avail = {k: w for k, w in SUSPICION_W.items() if factors[k] is not None}
    wsum = sum(avail.values())
    contrib = {k: (avail[k] * factors[k] / wsum if k in avail else 0.0) for k in SUSPICION_W}
    suspicion = sum(contrib.values())
    rules: list[str] = []
    corroborated = leak and (h_sc >= 0.4 or r_sc >= 0.3)
    if corroborated:
        suspicion += CORROBORATION_BONUS
        evidence.append("Independent roles agree: meter signal corroborated by "
                        + " and ".join(x for x, ok in (("pressure/work-order stress", h_sc >= 0.4),
                                                       ("citizen reports", r_sc >= 0.3)) if ok))

    # ---- confidence (weighted role self-confidence) ---------------------------------------
    cavail = {k: w for k, w in CONF_W.items() if role_conf[k] is not None}
    conf_parts = dict(role_conf)
    conf_cap = 1.0
    next_step = "monitor"

    # F1: report-driven, SCADA flat
    report_driven = r_sc >= 0.5 and t_sc is not None and t_sc < 0.3 and h_sc < 0.3
    if report_driven:
        conflicts.append(
            f"Citizen reports high ({rs.get('reports_raw_24h', 0)} raw / {rs.get('reports_distinct_24h', 0)} distinct) "
            f"but SCADA is flat: night flow {t.signals.get('night_flow_uplift_pct', 0):+.0f}% vs baseline, apparent loss "
            f"{t.signals.get('apparent_loss_kl', 0):.0f} vs {t.signals.get('apparent_loss_baseline_kl', 0):.0f} kL/day, "
            f"no live pressure event")
        suspicion = max(suspicion, 0.5 * r_sc)
        patterns = ["report_cluster_unconfirmed" if p == "report_cluster" else p for p in patterns]
        if conf_parts.get("hydraulic") is not None:
            conf_parts["hydraulic"] *= 0.5
        conf_cap = min(conf_cap, 0.40)
        next_step = "field_verify"
        rules.append("F1")
    # F2: billing artifact on the latest reading
    if billing_now:
        conflicts.append("Apparent loss is negative while inflow and night flow are flat: billing-batch artifact, "
                         "physical-loss suspicion suppressed")
        suspicion = min(suspicion, 0.15)
        conf_cap = min(conf_cap, 0.55)
        next_step = "meter_audit_review"
        rules.append("F2")
    elif billing_recent and not leak and next_step == "monitor":
        next_step = "meter_audit_review" if any(w["type"] == "meter_audit" and w["status"] != "closed" for w in work_orders) else "monitor"
    # F3: open suspected leak work order without meter support
    if open_leak_wos and t_sc is not None and t_sc < 0.3 and not report_driven:
        conflicts.append(f"{open_leak_wos[0]['wo_id']} (suspected_leak) is open {open_leak_wos[0]['age_days']:.1f} d "
                         f"but night flow and apparent loss show no physical-loss signal")
        if next_step == "monitor":
            next_step = "dma_review"
        rules.append("F3")
    if leak:
        next_step = "acoustic_verify"
        if not corroborated:
            # F6: a strong signal from one role alone is never enough to skip a human look
            caveats.append("Strong single-source signal (temporal role only): no corroborating pressure or report "
                           "evidence, human review required before dispatch")
            conf_parts["temporal"] = (conf_parts.get("temporal") or 0) * 0.9
            rules.append("F6")
    if leak and surge:
        evidence.append("Multi-cause: a demand surge (consumption and inflow up together, night flow flat) sits on top "
                        "of a persistent night-flow uplift; the surge explains the extra consumption, not the night flow")

    conf = (sum(CONF_W[k] * conf_parts[k] for k in cavail) / sum(cavail.values())) if cavail else 0.0
    if corroborated:
        conf *= 1.1
    # F4: stale / offline feeds
    if stale:
        conf *= 0.8
    if feed["status"] == "stale":
        conf *= 0.8
        conf_cap = min(conf_cap, CAP_FEED_STALE)
    elif feed["status"] == "offline":
        conf *= 0.7
        conf_cap = min(conf_cap, CAP_FEED_OFFLINE)
    if stale or feed["status"] in ("stale", "offline"):
        rules.append("F4")
    # F7: baseline mostly generated history -> at most "medium"
    gen_share = t.extra.get("gen_share") if t and "temporal" not in down else None
    if gen_share is not None and gen_share > GENERATED_SHARE_LIMIT:
        conf_cap = min(conf_cap, CAP_GENERATED)
        rules.append("F7")
        caveats.append(f"Confidence capped at medium: {100 * gen_share:.0f}% of the 28-day baseline is generated "
                       f"history, not observed data")
    # F5: role(s) down
    missing = [k for k in ROLES if role_status[k] == "down"]
    if missing:
        conf *= 0.85
        conf_cap = min(conf_cap, 0.6)
        caveats.insert(0, f"{', '.join(m.capitalize() for m in missing)} role DOWN: fused {4 - len(missing)}/4 roles")
        rules.append("F5")
    conf = round(clip01(min(conf, conf_cap)), 3)

    impact = factors["impact"] if factors["impact"] is not None else 0.5
    suspicion = clip01(suspicion)
    multiplier = 0.5 + 0.5 * impact
    priority = round(suspicion * multiplier, 4)
    base = sum(contrib.values()) + (CORROBORATION_BONUS if corroborated else 0.0)
    ledger = {"temporal": round(contrib["temporal"], 3), "hydraulic": round(contrib["hydraulic"], 3),
              "reports": round(contrib["reports"], 3),
              "corroboration": CORROBORATION_BONUS if corroborated else 0.0,
              "rule_adjustment": round(suspicion - base, 3),     # F1 floor / F2 ceiling / clipping
              "suspicion": round(suspicion, 3), "impact_multiplier": round(multiplier, 3),
              "priority_score": round(priority, 3)}

    degraded = [k for k in ROLES if role_status[k] in ("degraded", "down")]
    review = conf < REVIEW_THRESHOLD or bool(conflicts) or bool(degraded) or "F6" in rules

    # ---- headline -------------------------------------------------------------------------
    if leak and surge:
        headline = "Suspected physical loss with concurrent demand surge (multi-cause)"
    elif leak:
        extras = [x for x, ok in (("report cluster", "report_cluster" in patterns),
                                  ("pressure event", "pressure_event" in patterns)) if ok]
        headline = "Suspected physical loss: night-flow uplift" + ("".join(" + " + e for e in extras))
    elif report_driven:
        headline = "Unusual report cluster while SCADA is flat: needs verification"
    elif billing_now:
        headline = "Billing-batch artifact: not a physical-loss signal"
    elif open_leak_wos and t_sc is not None and t_sc < 0.3:
        headline = "Open suspected-leak work order without supporting meter signal"
    elif billing_recent:
        headline = "Recent billing artifact; metrics otherwise normal"
    elif surge:
        headline = "Demand surge (heat-type pattern); no loss signal"
    elif any(p in patterns for p in ("report_cluster", "pressure_event", "aging_work_order")):
        headline = "Residual signals (" + ", ".join(p.replace("_", " ") for p in patterns if p in
                   ("report_cluster", "pressure_event", "aging_work_order")) + ") without a meter anomaly: monitor"
    else:
        headline = "No unusual pattern"
    if stale or feed["status"] in ("stale", "offline"):
        headline += " [degraded data]"
    if not patterns:
        patterns = ["normal"]

    # ---- alternatives considered ----------------------------------------------------------
    alts = []
    if t and "temporal" not in down:
        sig = t.signals
        alts.append({"hypothesis": "physical_leak",
                     "verdict": "supported" if leak else ("partial" if report_driven or open_leak_wos else "rejected"),
                     "reason": (f"night flow {sig.get('night_flow_uplift_pct', 0):+.0f}% and apparent loss "
                                f"{sig.get('apparent_loss_kl', 0):.0f} vs {sig.get('apparent_loss_baseline_kl', 0):.0f} kL/day")})
        alts.append({"hypothesis": "billing_artifact",
                     "verdict": "supported" if billing_now else ("partial" if billing_recent else "rejected"),
                     "reason": ("negative apparent loss with flat inflow" if billing_now else
                                "artifact seen on an earlier day, excluded from baseline" if billing_recent else
                                "inflow moved with the loss; not a consumption-only change")})
        alts.append({"hypothesis": "demand_surge",
                     "verdict": ("partial" if surge and leak else "supported" if surge else "rejected"),
                     "reason": ("explains extra consumption but not the night-flow step" if surge and leak else
                                "consumption and inflow co-moved with flat night flow" if surge else
                                "no co-movement of consumption and inflow")})
    else:
        alts.append({"hypothesis": "physical_leak", "verdict": "unknown", "reason": "temporal role unavailable"})
    if rs.get("reports_raw_24h"):
        alts.append({"hypothesis": "report_noise",
                     "verdict": "partial" if report_driven else "rejected" if leak else "unknown",
                     "reason": (f"{100 * (rs.get('social_share') or 0):.0f}% social, SCADA flat: could be a local/building "
                                f"issue or rumour" if report_driven else
                                "reports co-occur with a meter signal" if leak else "not enough context")})
    if stale or feed["status"] in ("stale", "offline"):
        alts.append({"hypothesis": "data_staleness", "verdict": "supported",
                     "reason": f"pressure feed {feed['status']} since {feed.get('last_live')}; metrics may be outdated"})

    # ---- what humans still decide --------------------------------------------------------
    human = {
        "acoustic_verify": ["Confirm crew dispatch (system never auto-dispatches)",
                            "Decide on excavation only after the acoustic survey result"],
        "field_verify": ["Decide whether the reports reflect a real supply problem (call-back / ward check)",
                         "Decide if a crew is needed after verification"],
        "meter_audit_review": ["Confirm the billing batch with the billing team before any loss accounting",
                               "Decide whether the open work order should be re-typed or closed"],
        "dma_review": ["NRW analyst decides whether the open work order still needs a field visit"],
        "monitor": ["None required; re-check at next refresh"],
    }[next_step][:]
    if stale or feed["status"] in ("stale", "offline"):
        human.insert(0, "Decide whether to act on last-known data or wait for the feed to recover")
    if missing:
        human.insert(0, f"Rank built without {', '.join(missing)} role(s): review before acting")

    return {
        "dma_id": dma["dma_id"], "dma_name": dma["name"], "zone_code": dma["zone_code"],
        "lat": dma["centroid_lat"], "lon": dma["centroid_lon"],
        "priority_score": round(priority, 3), "confidence": conf, "confidence_band": band(conf),
        "review_required": bool(review), "auto_dispatch": False, "fallback": False,
        "pattern": _dedupe(patterns), "headline": headline,
        "factors": {k: (round(v, 3) if v is not None else None) for k, v in factors.items()},
        "role_status": {k: (v if v in ("ok", "degraded", "down", "no_data") else "ok") for k, v in role_status.items()},
        "evidence": _dedupe(evidence), "conflicts": conflicts, "caveats": _dedupe(caveats),
        "alternatives": alts, "human_decisions": human,
        "next_step": next_step, "next_step_label": NEXT_STEP_LABEL[next_step],
        "rules_fired": sorted(set(rules), key=lambda x: int(x[1:])), "ledger": ledger,
        "rank_frozen_at": feed.get("last_live") if feed["status"] in ("stale", "offline") else None,
        "_suspicion": round(suspicion, 3),
        "policy_version": POLICY_VERSION, "model_version": MODEL_VERSION, "as_of": as_of,
    }
