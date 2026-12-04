import pandas as pd
import streamlit as st

from client import fmt_ts, footer, get, post, show_banners
from theme import page_header

page_header("System", "Scenarios, health and resilience",
            "Replay the Data Pack scenarios, inject faults and check what the platform does when parts fail.")
status = show_banners()

health, live = get("/health")
if not live:
    st.error("API unreachable: health, scenario replay and fault toggles are unavailable. "
             "The other pages keep showing their last cached snapshot.")
    st.stop()

c1, c2, c3 = st.columns(3)
c1.metric("Liveness (/health)", health["status"])
ready, ready_live = get("/ready")
c2.metric("Readiness (/ready)", (ready or {}).get("status", "not ready") if ready_live else "not ready")
c3.metric("Pressure ingest", (status or {}).get("global_ingest_status", "—"))
counts = (status or {}).get("counts") or {}
st.caption(" · ".join(f"{k.replace('_', ' ')}: {v}" for k, v in counts.items()))


def run(label: str, path: str):
    with st.spinner(label):
        code, body = post(path)
    st.session_state["system_result"] = (label, code, body)
    st.rerun()


# ---------- scenario replay (rulebook §9) ----------
st.subheader("Scenario replay")
scen, _ = get("/api/scenarios")
active = set((status or {}).get("active_scenarios") or [])
for s in scen or []:
    a, b = st.columns([1, 5])
    if a.button(f"Replay {s['id']}", key=f"replay-{s['id']}"):
        run(f"Replaying scenario {s['id']}", f"/api/scenarios/{s['id']}/replay")
    b.markdown(f"**{s['id']}. {s['name']}**{' · ✅ applied' if s['id'] in active or s.get('applied') else ''}  \n"
               f"<small>Expected: {s['expected']}</small>", unsafe_allow_html=True)
x1, x2, x3 = st.columns(3)
if x1.button("Reset baseline (data + cases)", key="reset"):
    run("Resetting", "/api/reset")
if x2.button("Run invalid-ingest test", key="invalid"):
    run("Ingesting invalid_ingest.csv", "/api/ingest/invalid-test")
if x3.button("Apply holdout self-test", key="holdout"):
    run("Applying holdout_injection.csv", "/api/ingest/holdout")

if res := st.session_state.pop("system_result", None):
    label, code, body = res
    (st.success if code == 200 else st.error)(f"{label}: HTTP {code}")
    if isinstance(body, dict):
        for n in body.get("notes") or []:
            st.markdown(f"- {n}")
        if body.get("queue_top"):
            st.dataframe(pd.DataFrame(body["queue_top"]), hide_index=True, use_container_width=True)
        with st.expander("Raw response"):
            st.json(body)

# ---------- fault injection (rulebook §10) ----------
st.subheader("Fault injection (resilience demo)")
st.caption("A role DOWN → fusion uses the remaining roles and shows the gap · fusion DOWN → fallback ranker, "
           "every item needs review · db DOWN → read-only cached snapshot.")
faults = health.get("faults") or {}
cols = st.columns(6)
for col, role in zip(cols, ["temporal", "hydraulic", "reports", "impact", "fusion", "db"]):
    current = bool(faults.get(role))
    new = col.toggle(f"{role} DOWN", value=current, key=f"fault-{role}")
    if new != current:
        post("/api/admin/faults", {"role": role, "down": new})
        st.rerun()

# ---------- invalid ingest (rulebook §10, §12) ----------
st.subheader("Rejected ingest rows")
rej, _ = get("/api/ingest/rejections")
if rej:
    st.dataframe(pd.DataFrame([{"id": r["id"], "file": r["source_file"], "row": r["row_number"],
                                "reasons": "; ".join(r["reasons"]),
                                "raw": ", ".join(f"{k}={v}" for k, v in r["raw"].items() if k != "ground_truth_tag"),
                                "rejected_at": fmt_ts(r["rejected_at"])} for r in rej]),
                 use_container_width=True, hide_index=True)
else:
    st.caption("No rejected rows yet: press 'Run invalid-ingest test' (expects 6 of 6 rejected).")

# ---------- full audit (cases, work orders, scenarios) ----------
st.subheader("Audit trail (all entities)")
audit, _ = get("/api/audit?limit=100")
if audit:
    df = pd.DataFrame(audit)
    df["ts"] = df["ts"].map(fmt_ts)
    st.dataframe(df[["ts", "entity_type", "entity_id", "actor", "action", "from_status", "to_status", "note"]],
                 use_container_width=True, hide_index=True)
else:
    st.caption("No audit events yet.")

footer(status)
