import pandas as pd
import streamlit as st

from client import PUBLIC_API, crews_df, fmt_ts, get, post, show_banners
from theme import page_header

page_header("Cases", "Every case has an owner and a status",
            "Assign, acknowledge, escalate and close. Every change is written to the audit trail.")
show_banners()

WORKING = {"assigned", "acknowledged", "in_progress"}

cases, live = get("/api/cases")
cases = cases or []
queue, _ = get("/api/queue")
crews = crews_df()

# ---------- crew load (rulebook §1: crew limits) ----------
load: dict[str, int] = {}
for c in cases:
    if c["status"] in WORKING and c.get("sent_to"):
        load[c["sent_to"]] = load.get(c["sent_to"], 0) + 1

st.subheader("🚐 Crew load")
if crews.empty:
    st.caption("crews.csv not found.")
else:
    st.dataframe(pd.DataFrame([{
        "crew": r.crew_id, "type": r.crew_type, "status": r.status,
        "active jobs": f"{load.get(r.crew_id, 0)}/{r.max_jobs_per_shift}",
        "shift": f"{fmt_ts(r.shift_start)} → {fmt_ts(r.shift_end)}",
    } for r in crews.itertuples()]), use_container_width=True, hide_index=True)

# ---------- cases ----------
st.subheader("📂 Cases")
if not cases:
    st.info("No cases yet: open one from the Queue page.")
else:
    st.dataframe(pd.DataFrame(cases)[["case_id", "dma_id", "status", "owner", "sent_to", "next_step", "confidence", "wo_id"]],
                 use_container_width=True, hide_index=True)

    sel = st.selectbox("Case", [c["case_id"] for c in cases])
    case = next(c for c in cases if c["case_id"] == sel)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Status", case["status"])
    c2.metric("Owner", case["owner"] or "—")
    c3.metric("Sent to", case["sent_to"] or "—")
    c4.metric("Next step", case["next_step"] or "—")
    if (case["confidence"] or 0) < 0.6:
        st.warning(f"Confidence {case['confidence']} is below 0.6: assigning a crew requires human review confirmation.")
    if case["status"] == "resolved":
        st.info("Resolved: a coordinator verifies the outcome and closes the case.")

    crew_opts = [""] + [f"{r.crew_id} | {r.crew_type} | {r.status} | {load.get(r.crew_id, 0)}/{r.max_jobs_per_shift} jobs"
                        for r in crews.itertuples()]
    with st.form("action"):
        action = st.selectbox("Action", case["allowed_actions"])
        crew_pick = st.selectbox("Crew to send (for assign)", crew_opts)
        note = st.text_area("Note (required for false positive)")
        confirm = st.checkbox("I have reviewed the evidence (required when confidence < 0.6)")
        override = st.checkbox("Override crew availability / capacity (I accept the risk)")
        actor = st.selectbox("Acting as", ["coordinator", "crew_lead_night", "nrw_analyst"])
        if st.form_submit_button("Apply", disabled=not live):
            crew_id = crew_pick.split(" | ")[0] or None
            payload = {"action": action, "actor": actor, "note": note or None, "confirm_review": confirm}
            problems = []
            if crew_id:
                crow = crews[crews["crew_id"] == crew_id].iloc[0]
                if crow["status"] != "available":
                    problems.append(f"{crew_id} is {crow['status']}")
                if load.get(crew_id, 0) >= crow["max_jobs_per_shift"]:
                    problems.append(f"{crew_id} already has {load.get(crew_id, 0)}/{crow['max_jobs_per_shift']} active jobs")
                role = crow.get("assignee_role")
                payload["owner"] = role if isinstance(role, str) and role and role != "null" else crew_id
                payload["sent_to"] = crew_id
            if action in ("assign", "reassign") and problems and not override:
                st.error("Crew limit: " + "; ".join(problems) + ". Tick 'Override' to assign anyway.")
            else:
                code, body = post(f"/api/cases/{sel}/action", payload)
                if code == 200:
                    st.success(f"{sel} → {body['status']}")
                    st.rerun()
                else:
                    st.error(body.get("detail", body))

    st.subheader("Audit trail")
    audit, _ = get(f"/api/cases/{sel}/audit")
    audit_df = pd.DataFrame(audit or [])
    if not audit_df.empty:
        audit_df["ts"] = audit_df["ts"].map(fmt_ts)
        audit_df = audit_df[["ts", "actor", "action", "from_status", "to_status", "note"]]
    st.dataframe(audit_df, use_container_width=True, hide_index=True)
    st.link_button("⬇️ Export full audit (CSV)", f"{PUBLIC_API}/api/audit/export")

# ---------- open work (rulebook §1: watch open work) ----------
st.subheader("🛠️ Work orders (all DMAs, current state)")
wos = [{"dma_id": i["dma_id"], **w} for i in queue or [] for w in i.get("work_orders") or []]
if not wos:
    st.caption("No work orders in the current queue.")
else:
    wo = pd.DataFrame(wos)
    wo["assignee_role"] = wo["assignee_role"].fillna("unassigned").replace({"null": "unassigned"})
    wo["type"] = wo["type"].replace(
        {"illegal_connection_review": "connection_review (review category only, not a finding)"})
    st.dataframe(wo.sort_values("sla_hours_remaining"), use_container_width=True, hide_index=True)
    st.caption("From the live queue, sorted by SLA hours remaining. Scenario E closes WO-8831 here and moves its case to resolved.")
