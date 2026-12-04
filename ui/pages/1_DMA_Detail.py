"""Inspectable evidence for one DMA (rulebook §8, §13), from GET /api/dma/{id}."""
import pandas as pd
import streamlit as st

from client import fmt_ts, footer, get, show_banners
from logic import display_confidence
from theme import page_header

page_header("DMA detail", "Evidence you can inspect",
            "Night flow, apparent loss, citizen reports, work orders, pressure and nearby critical sites for one DMA.")
show_banners()

queue, _ = get("/api/queue")
ids = [i["dma_id"] for i in sorted(queue or [], key=lambda i: i["rank"])]
if not ids:
    st.info("No data yet: the API has not loaded the Data_Pack.")
    st.stop()
default = st.session_state.get("selected_dma")
dma_id = st.selectbox("DMA (in queue order)", ids, index=ids.index(default) if default in ids else 0)

d, live = get(f"/api/dma/{dma_id}")
if not d:
    st.error("DMA detail unavailable (API unreachable and no snapshot yet).")
    st.stop()

dma, item = d["dma"], d.get("queue_item") or {}
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Rank", f"#{item.get('rank', '?')}")
c2.metric("Priority", f"{item.get('priority_score', 0):.2f}")
conf_value, conf_band, _ = display_confidence(item)
c3.metric("Confidence", conf_value)
c3.markdown(conf_band)
c4.metric("Population (est.)", f"{dma['population_est']:,}" if dma.get("population_est") else "—")
c5.metric("Pipe km (est.)", dma.get("pipe_km_est") or "—")
st.markdown(f"**{dma['name']}** ({dma['zone_code']}) · {item.get('headline', '')}")

# ---------- metrics ----------
st.subheader("📈 Night flow & apparent loss")
m = pd.DataFrame(d.get("metrics") or [])
base = d.get("baseline") or {}
if m.empty:
    st.caption("No metric rows for this DMA.")
else:
    m["observed"] = m["source"] != "generated"
    m["day"] = m["ts"].str[:16].str.replace("T", " ")
    gen_share = base.get("generated_share")
    st.caption(f"{len(m)} rows · {int((~m['observed']).sum())} generated history rows (labelled `source=generated`, "
               f"see data note) · {int(m['observed'].sum())} observed/scenario rows. "
               f"28-day baseline: night flow median {base.get('night_flow_median')} kL/h, apparent loss median "
               f"{base.get('apparent_loss_median')} kL/day"
               + (f", {gen_share:.0%} of it generated" if gen_share is not None else "")
               + (f"; baseline frozen since {fmt_ts(base['frozen_since'])} while a drift alarm is active"
                  if base.get("frozen_since") else ""))
    chart = m.set_index("day")
    g1, g2 = st.columns(2)
    g1.caption("Night flow (kL/h): sustained rise above baseline suggests physical loss")
    g1.line_chart(pd.DataFrame({"night flow": chart["night_flow_kl_h"],
                                "baseline median": base.get("night_flow_median")}))
    g2.caption("Apparent loss (kL/day) = inflow − metered consumption")
    g2.bar_chart(chart[["apparent_loss_kl"]])
    for r in m[m["data_quality_flags"].map(lambda f: f != ["ok"])].itertuples():
        flags = "|".join(r.data_quality_flags)
        msg = f"{r.day}: data_quality_flags = `{flags}` (source {r.source})"
        if "billing_batch" in flags:
            msg += " → metered consumption rose while inflow did not: billing data artifact, not a leak."
        if "stale" in flags or "estimated" in flags:
            msg += " → stale/estimated: last known readings kept with their original timestamps."
        st.warning(msg)
    with st.expander("All metric rows"):
        st.dataframe(m.drop(columns=["day", "observed"]), use_container_width=True, hide_index=True)

# ---------- reports ----------
st.subheader("🗣️ Citizen reports (after NLP: language, DMA mapping, dedup, incidents)")
rep = pd.DataFrame(d.get("reports") or [])
if rep.empty:
    st.caption("No reports mapped to this DMA in the last window.")
else:
    n_raw, n_inc = len(rep), rep["incident_id"].nunique() if "incident_id" in rep else len(rep)
    n_dup = int(rep.get("is_duplicate", pd.Series(dtype=bool)).sum())
    st.caption(f"{n_raw} report(s) → {n_raw - n_dup} after copy removal → {n_inc} incident(s). "
               "Language is re-detected (the source label is not always right); unclear reports are flagged for review.")
    cols = [c for c in ("report_id", "ts", "channel", "text", "language", "language_detected", "intent",
                        "mapping_method", "needs_review", "is_duplicate", "duplicate_of", "incident_id") if c in rep]
    st.dataframe(rep[cols], use_container_width=True, hide_index=True)

# ---------- work orders ----------
st.subheader("🛠️ Work orders")
wo = pd.DataFrame(d.get("work_orders") or [])
if wo.empty:
    st.caption("No work orders for this DMA.")
else:
    wo["assignee_role"] = wo["assignee_role"].fillna("unassigned").replace({"null": "unassigned"})
    wo["type"] = wo["type"].replace(
        {"illegal_connection_review": "connection_review (review category only, not a finding)"})
    st.dataframe(wo, use_container_width=True, hide_index=True)

# ---------- pressure ----------
st.subheader("🔧 Pressure feed & events")
feed = d.get("feed_status") or {}
st.markdown(f"Feed **{feed.get('status', 'unknown')}** · sensor `{feed.get('sensor_id') or '—'}`"
            + (f" · last live {fmt_ts(feed.get('last_live'))}" if feed.get("last_live") else "")
            + (f" · {feed['delay_min']} min late" if feed.get("delay_min") else ""))
pe = pd.DataFrame(d.get("pressure_events") or [])
if not pe.empty:
    pe["ts_end"] = pe["ts_end"].map(lambda v: fmt_ts(v) if v else "ongoing")
    pe["ts_start"] = pe["ts_start"].map(fmt_ts)
    st.dataframe(pe, use_container_width=True, hide_index=True)

# ---------- critical sites ----------
st.subheader("🏥 Critical sites (in the DMA or within 400 m)")
sites = pd.DataFrame(d.get("critical_sites") or [])
if sites.empty:
    st.caption("No critical sites recorded.")
else:
    st.dataframe(sites, use_container_width=True, hide_index=True)

footer(item)
