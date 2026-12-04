import pandas as pd
import streamlit as st

from client import crews_df, fmt_ts, footer, get, post, show_banners
from logic import ROLE_LABEL, display_confidence, factor_text, is_quiet, is_stale, needs_review
from theme import chips, page_header, tiles

page_header("Priority queue", "Where should the next crew go?",
            "Decision support only: suspected loss, needs verification, unusual pattern. "
            "A human assigns every crew; nothing is dispatched automatically.")

if msg := st.session_state.pop("flash", None):
    st.success(msg)

status = show_banners()
queue, live = get("/api/queue")
cases, _ = get("/api/cases")
active_case = {c["dma_id"]: c for c in reversed(cases or []) if c.get("status") != "closed"}
can_act = live and not (status or {}).get("faults", {}).get("db")

if not queue:
    st.info("No queue yet. Start the API with `uvicorn app.main:app` (it loads the Data_Pack on startup).")
    st.stop()

queue = sorted(queue, key=lambda i: i.get("rank", 999))
cards = [i for i in queue if not is_quiet(i)]
quiet = [i for i in queue if is_quiet(i)]

# ---------- crew capacity (rulebook §1: rank under crew limits) ----------
crews = crews_df()
avail = crews[crews["status"] == "available"] if not crews.empty else crews
cap = int(avail["max_jobs_per_shift"].sum()) if not avail.empty else 0
wanting = [i for i in queue if i.get("dispatchable_crew")]

# ---------- KPI tiles ----------
degraded = [i for i in queue if (i.get("data_freshness") or {}).get("pressure_feed_status") in ("stale", "offline")]
tiles([
    {"label": "DMAs needing attention", "value": f"{len(cards)} of {len(queue)}", "hint": "unusual pattern, conflict or review"},
    {"label": "Waiting for human review", "value": sum(needs_review(i) for i in queue), "hint": "no auto dispatch",
     "alert": any(needs_review(i) for i in queue)},
    {"label": "Night crew slots", "value": f"{min(len(wanting), cap)} of {cap}", "hint": "suggested, never sent automatically"},
    {"label": "Pressure feeds degraded", "value": len(degraded), "hint": ", ".join(i["dma_id"] for i in degraded) or "all live",
     "alert": bool(degraded)},
    {"label": "Data as of (UTC)", "value": fmt_ts(queue[0].get("as_of"))[11:16] or "—",
     "hint": fmt_ts(queue[0].get("as_of"))[:10] + " · Bangladesh " + fmt_ts(queue[0].get("as_of"))[-9:-4]},
])

if not crews.empty:
    names = ", ".join(f"{r.crew_id} ({r.crew_type}, max {r.max_jobs_per_shift})" for r in avail.itertuples()) or "none"
    st.markdown(f"**Crews available now:** {names} · capacity **{cap}** job(s) · "
                f"**{len(wanting)}** item(s) recommend a crew")
    if len(wanting) > cap:
        st.warning(f"Only {cap} crew job(s) available: items beyond that wait for the next shift.")

st.markdown(f"**{len(cards)}** DMA(s) need attention · {len(quiet)} DMA(s) show no unusual pattern (table at the bottom)")

# ---------- queue cards ----------
for it in cards:
    dma = it["dma_id"]
    roles = it.get("role_status") or {}
    factors = it.get("factors") or {}
    sig = it.get("signals") or {}
    fr = it.get("data_freshness") or {}
    conf_value, conf_band, capped = display_confidence(it)
    case = active_case.get(dma)

    with st.container(border=True, key=f"qcard-{dma}"):
        c1, c2, c3 = st.columns([4, 1.4, 1.6])
        c1.subheader(f"#{it.get('rank', '?')}  {dma} — {it.get('dma_name', '')} ({it.get('zone_code', '')})")
        c1.markdown(f"**{it.get('headline', '')}**")
        c1.markdown(chips(it.get("pattern", []), "amber" if needs_review(it) else "")
                    + chips([f"rule {r}" for r in it.get("rules_fired") or []], "slate"), unsafe_allow_html=True)
        if is_stale(it):
            frozen = fr.get("rank_frozen_at")
            c1.markdown(":orange-background[🕒 Stale / degraded input for this DMA: confidence capped"
                        + (f"; rank frozen since {fmt_ts(frozen)}" if frozen else "") + "]")
        c2.metric("Priority", f"{it.get('priority_score', 0):.2f}")
        c3.metric("Confidence", conf_value)  # band on its own line: a metric delta would draw a misleading ↑/↓ arrow
        c3.markdown(conf_band)

        if it.get("fallback"):
            st.error("🛟 Fallback ranker produced this item (fusion unavailable): manual review required")
        if needs_review(it):
            st.warning("🔎 Human review required (review_required): no auto-dispatch"
                       + (" · high confidence ignored because input is stale" if capped else ""))

        for c in it.get("conflicts", []):
            st.error(f"⚖️ Conflict: {c}")
        for c in it.get("caveats", []):
            st.info(f"⏱️ Caveat: {c}")

        f1, f2 = st.columns(2)
        with f1:
            st.markdown("**Ranking factors (one per intelligence role)**")
            for name in dict.fromkeys([*ROLE_LABEL, *factors, *roles]):
                status_r = roles.get(name, "ok")
                icon = {"ok": "✅", "degraded": "⚠️", "no_data": "▫️"}.get(status_r, "⛔")
                v = factors.get(name)
                st.markdown(f"{icon} {ROLE_LABEL.get(name, name)}: **{factor_text(v)}** ({status_r})")
                st.progress(min(max(float(v), 0.0), 1.0) if v is not None else 0.0)
            led = it.get("ledger")
            if led:
                st.markdown("**Why this rank** (additive score ledger)")
                st.dataframe(pd.DataFrame([
                    {"part": "temporal", "value": led["temporal"]}, {"part": "hydraulic", "value": led["hydraulic"]},
                    {"part": "reports", "value": led["reports"]}, {"part": "corroboration", "value": led["corroboration"]},
                    {"part": "rule adjustment", "value": led["rule_adjustment"]},
                    {"part": "= suspicion", "value": led["suspicion"]},
                    {"part": "× impact multiplier", "value": led["impact_multiplier"]},
                    {"part": "= priority", "value": led["priority_score"]}]), hide_index=True, use_container_width=True)
            elif it.get("fallback"):
                st.caption("No score ledger: fallback ordering uses simple rules only.")
        with f2:
            st.markdown("**Evidence**")
            for e in it.get("evidence", []):
                st.markdown(f"- {e}")
            band = sig.get("est_loss_band_kl_day")
            sites = it.get("critical_sites") or []
            st.markdown("**Impact:** "
                        + (f"estimated loss {band[0]}–{band[1]} kL/day" if band else "loss band n/a")
                        + ("; critical sites within 400 m: " + ", ".join(
                            f"{s['name']} ({s['site_type']}, {s['distance_m']} m)" for s in sites)
                           if sites else "; no critical site within 400 m"))
            for w in it.get("work_orders") or []:
                sla = w.get("sla_hours_remaining")
                line = (f"⏳ **{w['wo_id']}** {w['type']} · {w['status']} · open {w.get('age_days', 0):.0f} d · "
                        f"SLA {sla:g} h left · owner `{w.get('assignee_role') or 'unassigned'}`")
                if sla is not None and sla <= 24:
                    st.warning(line)
                else:
                    st.markdown(line)

        st.markdown(f"🕒 **Data as of:** metrics {fmt_ts(fr.get('metrics_ts'))} "
                    f"(flags: {', '.join(fr.get('metrics_flags') or ['—'])}) · pressure feed **{fr.get('pressure_feed_status', '—')}**"
                    + (f", last live {fmt_ts(fr.get('pressure_last_live'))}" if fr.get("pressure_last_live") else "")
                    + (f", {fr['pressure_delay_min']} min late" if fr.get("pressure_delay_min") else "")
                    + f" · last report {fmt_ts(fr.get('reports_last_ts'))}")
        st.markdown(f"➡️ **Next step:** {it.get('next_step_label') or it.get('next_step')} · "
                    f"**Crew:** `{it.get('dispatchable_crew') or 'none'}`")
        if it.get("crew_note"):
            st.caption(it["crew_note"])
        if case:
            st.markdown(f"📂 **Case {case['case_id']}** · status **{case['status']}** · "
                        f"owner `{case.get('owner') or '—'}` · sent to `{case.get('sent_to') or '—'}`")

        with st.expander("🧭 Alternatives considered & what a human must decide"):
            alts = it.get("alternatives") or []
            if alts:
                st.dataframe(pd.DataFrame(alts), hide_index=True, use_container_width=True)
            else:
                st.caption("No alternatives recorded for this item.")
            st.markdown("**Human decides:**")
            for h in it.get("human_decisions") or ["Whether and whom to assign."]:
                st.markdown(f"- {h}")

        with st.expander("🇧🇩 বাংলা সতর্কবার্তা (Bangla alert)"):
            alert = it.get("alert_bn") or {}
            if alert.get("text"):
                st.markdown(alert["text"])
                st.caption("Template text built by the backend from this item's own fields; cites: "
                           + ", ".join(alert.get("cites") or []))

        b1, b2, _ = st.columns([1, 1, 3])
        open_wo = next((w["wo_id"] for w in it.get("work_orders") or [] if w.get("status") != "closed"), None)
        if b1.button("📂 Open case", key=f"case-{dma}", disabled=not can_act or case is not None,
                     help="A case is already active for this DMA" if case else None):
            code, body = post("/api/cases", {"dma_id": dma, "title": it.get("headline", "")[:200],
                                             "next_step": it.get("next_step"), "confidence": it.get("confidence"),
                                             "actor": "coordinator", "wo_id": open_wo})
            if code == 200:
                st.session_state["flash"] = f"Created {body['case_id']}: go to the Cases page to assign it"
                st.rerun()
            else:
                st.error(body.get("detail", body))
        if b2.button("🔍 DMA details", key=f"dma-{dma}"):
            st.session_state["selected_dma"] = dma
            st.switch_page("pages/1_DMA_Detail.py")

if quiet:
    st.subheader("DMAs with no unusual pattern")
    st.dataframe(pd.DataFrame([{
        "rank": i["rank"], "dma_id": i["dma_id"], "name": i.get("dma_name"), "priority": i.get("priority_score"),
        "confidence": display_confidence(i)[0], "headline": i.get("headline"),
        "hydraulic": (i.get("role_status") or {}).get("hydraulic")} for i in quiet]),
        hide_index=True, use_container_width=True)

footer(queue[0])
