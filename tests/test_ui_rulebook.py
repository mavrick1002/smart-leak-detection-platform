"""Operator-UI validation against the NeuraHack 2026 rulebook, on the real merged backend.

Starts the real API (Person A's intelligence + Person B's platform) on a spare port with its own DB,
replays the real scenarios through the API, renders each Streamlit page headlessly
(streamlit.testing.AppTest) and checks what the operator sees. Test names cite the rulebook section.
"""
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ui"))

BANNED = ("theft", "steal", "illegal", "fraud", "confirmed leak", "leak confirmed")
FAULT_KEYS = ("temporal", "hydraulic", "reports", "impact", "fusion", "db")


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(scope="module")
def api():
    import client
    port = _free_port()
    db = ROOT / "data" / f"ui_test_{port}.db"
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db.as_posix()}", "LOG_LEVEL": "WARNING"}
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)],
                            cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    for _ in range(240):
        try:
            if requests.get(url + "/ready", timeout=1).status_code == 200:
                break
        except requests.RequestException:
            pass
        time.sleep(0.5)
    else:
        proc.kill()
        pytest.fail("API did not become ready")
    client.API = url
    yield url
    proc.terminate()
    proc.wait(10)
    try:
        db.unlink(missing_ok=True)
    except PermissionError:
        pass  # Windows may hold the SQLite file briefly; data/*.db is git-ignored


def fresh(api, *scenarios):
    for f in FAULT_KEYS:
        requests.post(api + "/api/admin/faults", json={"role": f, "down": False}, timeout=10)
    assert requests.post(api + "/api/reset", timeout=60).status_code == 200
    for s in scenarios:
        assert requests.post(api + f"/api/scenarios/{s}/replay", timeout=60).status_code == 200


def fault(api, role, down):
    requests.post(api + "/api/admin/faults", json={"role": role, "down": down}, timeout=10)


def run(page: str, **state):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "ui" / page), default_timeout=90)
    for k, v in state.items():
        at.session_state[k] = v
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def texts(at) -> str:
    parts = []
    for kind in ("title", "subheader", "markdown", "caption", "warning", "error", "info", "success"):
        parts += [str(e.value) for e in getattr(at, kind)]
    parts += [f"{m.label} {m.value} {m.delta}" for m in at.metric]
    parts += [e.label for e in at.expander]
    return "\n".join(parts)


def frames(at) -> list:
    return [d.value for d in at.dataframe]


def card(at, dma: str) -> int:
    heads = [s.value for s in at.subheader]
    return next(i for i, h in enumerate(heads) if dma in h)


# ---------------- Queue page: baseline ----------------

def test_s6_ranked_queue_in_rank_order(api):
    fresh(api)
    heads = [s.value for s in run("app.py").subheader if s.value.startswith("#")]
    ranks = [int(h.split()[0][1:]) for h in heads]
    assert ranks == sorted(ranks) and heads[0].startswith("#1  DMA-GUL-014")


def test_s7_four_roles_named_on_every_card(api):
    at = run("app.py")
    n_cards = sum(s.value.startswith("#") for s in at.subheader)
    t = texts(at)
    for label in ("Temporal / NRW anomaly", "Hydraulic / stress", "Citizen reports (NLP)", "Impact ranker"):
        assert t.count(label) >= n_cards, label


def test_s7_confidence_and_review_banner(api):
    at = run("app.py")
    n_cards = sum(s.value.startswith("#") for s in at.subheader)
    assert sum(m.label == "Confidence" for m in at.metric) == n_cards
    assert any("review_required" in w.value for w in at.warning)  # JTR-002 (rule F3)


def test_s6_two_plus_risk_patterns_and_explicit_ledger(api):
    at = run("app.py")
    t = texts(at)  # patterns are rendered as chips in markdown
    assert sum(f">{p}<" in t for p in ("night_flow_uplift", "report_cluster", "billing_artifact", "pressure_event")) >= 2
    assert "Why this rank" in t
    ledger = [f for f in frames(at) if "part" in f.columns][0]
    assert "= priority" in set(ledger["part"])


def test_s7_fusion_conflict_shown(api):
    assert any("Conflict" in e.value for e in run("app.py").error)


def test_s8_evidence_impact_sla_next_step_caveat(api):
    t = texts(run("app.py"))
    for needle in ("Evidence", "Impact:", "estimated loss", "Mohammadpur Community Clinic", "WO-8831",
                   "SLA 36 h left", "Next step:", "Acoustic crew", "Caveat:", "Data as of:"):
        assert needle in t, needle


def test_s8_alternatives_human_decisions_and_bangla_alert(api):
    at = run("app.py")
    assert any("Alternatives" in e.label for e in at.expander)
    t = texts(at)
    assert "Human decides:" in t and "পরবর্তী নিরাপদ পদক্ষেপ" in t
    alts = [f for f in frames(at) if "verdict" in f.columns]
    assert alts and set(alts[0]["verdict"]) <= {"supported", "partial", "rejected", "unknown"}


def test_s1_crew_limits_and_quiet_table(api):
    at = run("app.py")
    t = texts(at)
    assert "CREW-N1" in t and "capacity **2**" in t
    assert "DMAs with no unusual pattern" in t


def test_s14_status_banners_on_top(api):
    assert any("human review" in i.value for i in run("app.py").info)


# ---------------- Resilience (§10) ----------------

def test_s10_role_down_surfaces_gap(api):
    fresh(api)
    fault(api, "reports", True)
    try:
        at = run("app.py")
        assert any("Reports role DOWN" in w.value for w in at.warning)
        assert "Citizen reports (NLP): **n/a** (down)" in texts(at)
    finally:
        fault(api, "reports", False)


def test_s10_fusion_down_fallback_ranker(api):
    fault(api, "fusion", True)
    try:
        at = run("app.py")
        assert any("FALLBACK RANKER ACTIVE" in e.value for e in at.error)
        assert any("Fallback ranker produced this item" in e.value for e in at.error)
    finally:
        fault(api, "fusion", False)


def test_s10_db_down_read_only_snapshot(api):
    run("app.py")
    fault(api, "db", True)
    try:
        at = run("app.py")
        assert any("Database unavailable" in e.value for e in at.error)
        assert all(b.disabled for b in at.button if b.label == "📂 Open case")
        assert sum(s.value.startswith("#") for s in at.subheader) >= 3
    finally:
        fault(api, "db", False)


def test_s10_api_down_shows_cached_snapshot(api):
    import client
    run("app.py")
    client.API = "http://127.0.0.1:9"
    try:
        at = run("app.py")
        assert any("API unreachable" in e.value for e in at.error)
        assert sum(s.value.startswith("#") for s in at.subheader) >= 3
    finally:
        client.API = api


# ---------------- Scenarios (§9, §14: rehearse B and C) ----------------

def test_s9_scenario_c_per_dma_degraded_mode(api):
    fresh(api, "C")
    at = run("app.py")
    t = texts(at)
    assert t.count("Stale / degraded input for this DMA") == 2
    assert "rank frozen since 2025-12-01 14:32 UTC (20:32 BD)" in t
    assert "rank frozen since 2025-12-01 10:05 UTC (16:05 BD)" in t
    assert "208 min late" in t and "475 min late" in t
    assert "🟢 HIGH" not in t
    assert any("pressure feed stale" in w.value for w in at.warning)


def test_s9_scenario_b_report_flood_verification_first(api):
    fresh(api, "B")
    at = run("app.py")
    heads = [s.value for s in at.subheader if s.value.startswith("#")]
    dhn = next(h for h in heads if "DMA-DHN-003" in h)
    assert int(dhn.split()[0][1:]) >= 3  # does not outrank physical-loss DMAs
    t = texts(at)
    assert "Verification first" in t and "SCADA is flat" in t and "১০টি অভিযোগ" in t


def test_s9_scenario_e_case_sync_visible(api):
    fresh(api)
    cid = requests.post(api + "/api/cases", json={"dma_id": "DMA-GUL-014", "title": "t", "confidence": 0.69,
                                                  "wo_id": "WO-8831"}).json()["case_id"]
    requests.post(api + f"/api/cases/{cid}/action", json={"action": "assign", "actor": "coordinator",
                                                          "owner": "crew_lead_night", "sent_to": "CREW-N1"})
    requests.post(api + "/api/scenarios/E/replay", timeout=60)
    at = run("pages/3_Cases.py")
    m = {x.label: x.value for x in at.metric}
    assert m["Status"] == "resolved" and m["Owner"] == "crew_lead_night"
    wo = [f for f in frames(at) if "wo_id" in f.columns and "sla_hours_remaining" in f.columns][0]
    assert wo.set_index("wo_id").loc["WO-8831", "status"] == "closed"


# ---------------- Cases page (§3, §4, §16) ----------------

def test_s4_case_owner_sent_to_status_audit_and_crew_load(api):
    fresh(api)
    cid = requests.post(api + "/api/cases", json={"dma_id": "DMA-MDP-007", "title": "t", "confidence": 0.55}).json()["case_id"]
    requests.post(api + f"/api/cases/{cid}/action", json={"action": "assign", "actor": "coordinator",
                                                          "owner": "crew_lead_night", "sent_to": "CREW-N1",
                                                          "confirm_review": True})
    at = run("pages/3_Cases.py")
    m = {x.label: x.value for x in at.metric}
    assert (m["Status"], m["Owner"], m["Sent to"]) == ("assigned", "crew_lead_night", "CREW-N1")
    assert any("below 0.6" in w.value for w in at.warning)
    audit = [f for f in frames(at) if "action" in f.columns and "actor" in f.columns][0]
    assert list(audit["action"]) == ["create", "assign"] and audit["ts"].str.contains("UTC").all()
    crew = [f for f in frames(at) if "active jobs" in f.columns][0]
    assert crew.set_index("crew").loc["CREW-N1", "active jobs"] == "1/2"
    q = run("app.py")
    assert "owner `crew_lead_night` · sent to `CREW-N1`" in texts(q)
    assert q.button(key="case-DMA-MDP-007").disabled


# ---------------- DMA detail (§8, §12, §13) ----------------

def test_s12_dma_detail_generated_rows_labelled_and_billing_explained(api):
    fresh(api)
    at = run("pages/1_DMA_Detail.py", selected_dma="DMA-DHN-003")
    t = texts(at)
    assert "generated history rows" in t and "billing data artifact, not a leak" in t
    for df in frames(at):
        assert "ground_truth_tag" not in df.columns


def test_s9b_dma_detail_shows_dedup_and_incidents(api):
    fresh(api, "B")
    t = texts(run("pages/1_DMA_Detail.py", selected_dma="DMA-DHN-003"))
    assert "after copy removal" in t and "incident(s)" in t


# ---------------- Map + System (§6, §9, §10, §12) ----------------

def test_map_renders(api):
    fresh(api)
    run("pages/2_Map.py")


def test_s9_s10_system_page_controls_and_rejections(api):
    fresh(api)
    requests.post(api + "/api/ingest/invalid-test", timeout=60)
    at = run("pages/4_System.py")
    assert len(at.toggle) == 6
    assert {f"Replay {s}" for s in "ABCDE"} <= {b.label for b in at.button}
    rej = [f for f in frames(at) if "reasons" in f.columns][0]
    assert len(rej) == 6


# ---------------- Guardrails across every page (§15) ----------------

def test_s15_safe_wording_on_all_pages(api):
    fresh(api, "A", "B")
    pages = [("pages/0_Overview.py", {}), ("app.py", {}), ("pages/1_DMA_Detail.py", {"selected_dma": "DMA-GUL-014"}),
             ("pages/1_DMA_Detail.py", {"selected_dma": "DMA-DHN-003"}),
             ("pages/1_DMA_Detail.py", {"selected_dma": "DMA-JTR-002"}),
             ("pages/2_Map.py", {}), ("pages/3_Cases.py", {}), ("pages/4_System.py", {})]
    for page, state in pages:
        at = run(page, **state)
        blob = texts(at).lower() + " ".join(df.to_string().lower() for df in frames(at))
        hits = [w for w in BANNED if w in blob]
        assert not hits, f"{page}: {hits}"


# ---------------- Overview landing page + water theme ----------------

def test_overview_landing_page_uses_live_data_and_one_primary_action(api):
    fresh(api)
    at = run("pages/0_Overview.py")
    t = texts(at)
    assert "Send tonight" in t and "where water is really" in t
    assert "Live now: 8 DMAs watched · 241 meter readings" in t           # proof line comes from /api/status
    assert "DMA-GUL-014" in t                                              # live queue preview
    assert len(at.expander) >= 6                                           # FAQ
    for banned in ("revolutionize", "supercharge", "cutting edge", "effortless", "world class"):
        assert banned not in t.lower()


def test_overview_static_copy_has_no_hyphens_in_sentences():
    """Skill rule B1: no hyphens inside visible copy (identifiers like DMA IDs and CSS are excluded)."""
    import re
    src = (ROOT / "ui" / "pages" / "0_Overview.py").read_text(encoding="utf-8")
    src = re.sub(r"<style>.*?</style>", " ", src, flags=re.S)
    literals = re.findall(r'"([^"\n]{12,})"', src)
    sentences = [s for s in literals if re.search(r"[A-Z][a-z]+ [a-z]+", s)]
    text = " ".join(re.sub(r'<[^>]+>|style=\S+|class=\S+', " ", s) for s in sentences)
    hits = re.findall(r".{0,25}[A-Za-z] ?- ?[A-Za-z].{0,25}", text)
    assert not hits, hits[:3]


def test_navigation_entry_point_renders():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "ui" / "main.py"), default_timeout=90).run()
    assert not at.exception, [e.value for e in at.exception]
