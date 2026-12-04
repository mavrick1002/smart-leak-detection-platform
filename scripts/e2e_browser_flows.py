"""Click through two end-to-end operator flows in headless Edge (rulebook §9: detect → explain →
prioritize → assign → monitor → recover) and report what the operator sees at each step.

Flow 1: GUL-014 suspected leak → open case → assign CREW-N1 → acknowledge → Scenario E (repair)
        → case resolved by the work-order closure → coordinator closes → rank refreshed.
Flow 2: Scenario B report flood → DHN-003 case → assign refused without human review
        → NRW analyst marks a false positive with a note → audit.

WARNING: it resets the database it talks to. Use a separate API, never the demo instance.
Run it from its own venv (Playwright's greenlet pin conflicts with locust in the project venv):
    python -m venv .pwvenv && .pwvenv\\Scripts\\pip install playwright==1.49.1
    $env:DATABASE_URL="sqlite:///./data/e2e.db"; uvicorn app.main:app --port 8015         # terminal 1
    $env:API_URL="http://127.0.0.1:8015"; streamlit run ui/main.py --server.port 8603       # terminal 2
    .pwvenv\\Scripts\\python scripts/e2e_browser_flows.py http://localhost:8603 http://127.0.0.1:8015 e2e_shots
Uses the Microsoft Edge that ships with Windows (channel="msedge"); no browser download needed.
Last run 2026-12-04: 17/17 checks passed.
"""
import json
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

UI, API, OUT = sys.argv[1], sys.argv[2], Path(sys.argv[3])
OUT.mkdir(parents=True, exist_ok=True)
results = []


def api(path, method="GET"):
    req = urllib.request.Request(API + path, method=method, data=b"{}" if method == "POST" else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read() or b"null")


def check(name, ok, detail=""):
    results.append((name, ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def settle(pg):
    for _ in range(90):
        time.sleep(0.5)
        if pg.locator('[data-testid="stStatusWidget"]').count() == 0:
            break
    time.sleep(1)


def goto(pg, path):
    pg.goto(f"{UI}/{path}")
    pg.wait_for_selector("h1", timeout=60000)
    settle(pg)


def pick(pg, label, option_text):
    box = pg.locator('[data-testid="stSelectbox"]').filter(has_text=label).first
    box.click()
    pg.get_by_role("option").filter(has_text=option_text).first.click()
    time.sleep(0.5)


def metric(pg, label):
    m = pg.locator('[data-testid="stMetric"]').filter(has_text=label).first
    return m.locator('[data-testid="stMetricValue"]').inner_text().strip()


def apply_action(pg, action, crew=None, note=None, review=False):
    pick(pg, "Action", action)
    if crew:
        pick(pg, "Crew to send", crew)
    if note:
        pg.locator('[data-testid="stTextArea"] textarea').first.fill(note)
    if review:
        pg.get_by_text("I have reviewed the evidence").click()
    pg.get_by_role("button", name="Apply").click()
    settle(pg)


with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True)
    pg = b.new_page(viewport={"width": 1440, "height": 1000})

    # ---------------- Flow 1: GUL-014 physical loss → repair → close ----------------
    api("/api/reset", "POST")
    goto(pg, "queue")
    body = " ".join(pg.inner_text("body").split())
    check("F1 detect: GUL-014 ranked #1 with evidence", "#1 DMA-GUL-014" in body and "Night flow 21.5 kL/h" in body)
    check("F1 explain: ledger, alternatives, Bangla alert present",
          "Why this rank" in body and "Alternatives considered" in body and "বাংলা সতর্কবার্তা" in body)
    check("F1 prioritize: crew suggestion within capacity", "capacity 2 job(s)" in body and "CREW-N1" in body)
    pg.locator(".st-key-case-DMA-GUL-014 button").click()
    settle(pg)
    check("F1 case opened from the queue", "Created CASE-0001" in pg.inner_text("body"))
    goto(pg, "Cases")
    apply_action(pg, "assign", crew="CREW-N1")
    check("F1 assign: status/owner/sent-to", (metric(pg, "Status"), metric(pg, "Owner"), metric(pg, "Sent to"))
          == ("assigned", "crew_lead_night", "CREW-N1"),
          f"{metric(pg, 'Status')}, {metric(pg, 'Owner')}, {metric(pg, 'Sent to')}")
    apply_action(pg, "acknowledge")
    check("F1 crew acknowledges", metric(pg, "Status") == "acknowledged")
    goto(pg, "queue")
    check("F1 monitor: queue card shows the case", "Case CASE-0001" in pg.inner_text("body"))
    pg.screenshot(path=str(OUT / "flow1_queue_with_case.png"))
    goto(pg, "System")
    pg.get_by_role("button", name="Replay E").click()
    settle(pg)
    check("F1 recover: Scenario E replayed", "Replaying scenario E: HTTP 200" in pg.inner_text("body"))
    goto(pg, "Cases")
    check("F1 recover: case resolved by WO closure", metric(pg, "Status") == "resolved")
    apply_action(pg, "close")
    check("F1 coordinator closes the case", metric(pg, "Status") == "closed")
    audit = [a["action"] for a in api("/api/cases/CASE-0001/audit")]
    check("F1 audit trail complete", audit == ["create", "assign", "acknowledge", "work_order_closed", "close"], str(audit))
    gul = next(i for i in api("/api/queue") if i["dma_id"] == "DMA-GUL-014")
    check("F1 rank refreshed after repair", gul["rank"] > 1 and gul["next_step"] == "monitor", f"rank {gul['rank']}")
    pg.screenshot(path=str(OUT / "flow1_cases_closed.png"), full_page=True)

    # ---------------- Flow 2: Scenario B report flood → verify → false positive ----------------
    goto(pg, "System")
    pg.get_by_role("button", name="Reset baseline (data + cases)").click()
    settle(pg)
    goto(pg, "System")
    pg.get_by_role("button", name="Replay B").click()
    settle(pg)
    goto(pg, "queue")
    body = pg.inner_text("body")
    check("F2 detect: report flood conflict shown", "SCADA is flat" in body and "Verification first" in body)
    pg.locator(".st-key-case-DMA-DHN-003 button").click()
    settle(pg)
    goto(pg, "Cases")
    dhn_cases = [c for c in api("/api/cases") if c["dma_id"] == "DMA-DHN-003"]
    check("F2 case for DHN-003 opened from the queue (st.dataframe is canvas, so checked via API)",
          len(dhn_cases) == 1 and dhn_cases[0]["status"] == "open")
    apply_action(pg, "assign", crew="CREW-N1")
    body = pg.inner_text("body")
    check("F2 low confidence: assign refused without review", "human review confirmation required" in body
          and metric(pg, "Status") == "open")
    pg.screenshot(path=str(OUT / "flow2_review_refused.png"), full_page=True)
    apply_action(pg, "mark_false_positive", note="Viral social posts; SCADA flat; call-back found supply normal")
    check("F2 analyst documents a false positive", metric(pg, "Status") == "closed")
    case_id = api("/api/cases")[0]["case_id"]
    last = api(f"/api/cases/{case_id}/audit")[-1]
    check("F2 false-positive note in audit", last["action"] == "mark_false_positive" and "Viral" in (last["note"] or ""))
    b.close()

print(f"\n{sum(ok for _, ok in results)}/{len(results)} checks passed")
