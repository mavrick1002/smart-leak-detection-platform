"""Overview: the landing page of the platform (layout A, classic hero plus sections).

Every number on this page is either live from the API or a measured project result
(loadtest/RESULTS.md, docs/VALIDATION_RESULTS.md, pytest). Nothing is invented.
"""
import streamlit as st
import streamlit.components.v1 as components

from client import get
from logic import display_confidence, needs_review
from theme import chips, esc

status, live = get("/api/status")
queue, _ = get("/api/queue")
counts = (status or {}).get("counts") or {}
top = sorted(queue or [], key=lambda i: i.get("rank", 99))[:3]


def cta(key: str) -> None:
    """The single primary action. Falls back to a plain link when the page runs outside st.navigation."""
    try:
        st.page_link("app.py", label="Open the priority queue  →")
    except Exception:  # noqa: BLE001 - page registry unavailable (page run on its own)
        st.markdown('<a class="title-3" href="/queue" target="_self">Open the priority queue  →</a>', unsafe_allow_html=True)


# ---------------- hero ----------------
left, right = st.columns([1.4, 1], gap="large")
with left:
    st.markdown(
        '<div class="wlp-hero" style="margin-top:24px">'
        '<div class="wlp-eyebrow caption-3">NRW command platform · for a city water utility control room</div>'
        '<h1 class="heading-2">Send tonight\'s&nbsp;crew<br>where water is really&nbsp;lost</h1>'
        '<p class="wlp-sub body-3" style="margin-top:16px">Four intelligence roles read night flow, pressure, '
        'work orders and citizen reports in Bangla and English, then rank every DMA with the evidence and the '
        'confidence behind it. People decide. The system never dispatches on its own.</p></div>',
        unsafe_allow_html=True)
    st.write("")
    cta("top")
    proof = (f"Live now: {counts.get('dmas', '—')} DMAs watched · {counts.get('metric_rows', '—')} meter readings · "
             f"{counts.get('review_required', '—')} item(s) waiting for human review · "
             f"policy {(status or {}).get('policy_version', '—')}") if live else "API offline: showing the last snapshot"
    st.markdown(f'<p class="caption-5 wlp-muted" style="margin-top:12px">{esc(proof)}</p>', unsafe_allow_html=True)

with right:
    rows = ""
    for it in top:
        conf, band, _ = display_confidence(it)
        tone = "amber" if needs_review(it) else "teal"
        rows += (f'<div style="display:flex;align-items:flex-start;gap:12px;padding:16px 0;border-top:1px solid #E3EDF5">'
                 f'<span class="wlp-rank caption-3">#{it["rank"]}</span><div style="flex:1">'
                 f'<div class="title-3" style="color:#0B2540">{esc(it["dma_id"])} · {esc(it.get("dma_name", ""))}</div>'
                 f'<div class="body-6 wlp-muted" style="margin:4px 0 8px 0">{esc(it.get("headline", ""))}</div>'
                 f'{chips([f"confidence {conf}"], tone)}{chips([it.get("next_step_label") or it.get("next_step")], "slate")}'
                 f'</div></div>')
    st.markdown(
        '<div class="wlp-card" style="margin-top:24px;box-shadow:0 24px 48px rgba(11,37,64,.08)">'
        '<div style="display:flex;justify-content:space-between;align-items:center">'
        '<span class="title-4" style="color:#0B2540">Priority queue · live</span>'
        f'<span class="wlp-chip caption-4 {"teal" if live else "amber"}">{"connected" if live else "snapshot"}</span></div>'
        f'{rows or "<p class=body-6>No data yet. Start the API.</p>"}</div>', unsafe_allow_html=True)

# ---------------- problem to solution ----------------
st.markdown('<div class="wlp-section"><div class="wlp-eyebrow caption-3">The control room problem</div>'
            '<h2 class="heading-4" style="color:#0B2540;max-width:680px;margin:8px 0 24px 0">'
            'One night crew. Eight DMAs. Signals that disagree.</h2></div>', unsafe_allow_html=True)
PAIRS = [
    ("Night flow creeps up for a week", "A robust 28 day baseline with CUSUM catches slow drift and freezes the baseline so a long leak never becomes the new normal."),
    ("A billing batch looks like a leak", "Billed water rising while inflow stays flat is recognised as a data artifact and sent to a desk review, not a crew."),
    ("Ten posts repeat the same rumour", "Copies and translations collapse into incidents. Social posts count less. Reports alone never outrank meter evidence."),
    ("The pressure feed goes quiet", "Confidence is capped, the rank is frozen on the last known reading, and the screen says since when."),
]
cols = st.columns(4, gap="medium")
for col, (problem, answer) in zip(cols, PAIRS):
    col.markdown(f'<div class="wlp-card"><div class="caption-3" style="color:#B45309">Problem</div>'
                 f'<div class="title-2" style="color:#0B2540;margin:4px 0 16px 0">{esc(problem)}</div>'
                 f'<div class="caption-3 k">What the platform does</div>'
                 f'<div class="body-6" style="color:#33506A;margin-top:4px">{esc(answer)}</div></div>',
                 unsafe_allow_html=True)

# ---------------- tagline reveal (word by word on scroll) ----------------
TAGLINE = ["Every alert carries its evidence.", "Every case has an owner.", "Stale data never looks certain."]
words = " ".join(f'<span class="w">{esc(w)}</span>' for line in TAGLINE for w in line.split() + ["<br>"]
                 ).replace('<span class="w">&lt;br&gt;</span>', "<br>")
components.html(f"""
<!doctype html><html><head>
<link href="https://fonts.googleapis.com/css2?family=Manrope:wght@600&display=swap" rel="stylesheet">
<style>
  body {{ margin:0; background:#F3F8FC; font-family:'Manrope',system-ui,sans-serif; }}
  .wrap {{ padding:64px 0 48px 0; }}
  p {{ max-width:680px; margin:0; font-size:2.25rem; line-height:2.5rem; font-weight:600; color:#0B2540; letter-spacing:-0.01em; }}
  p span.w {{ opacity:.28; transition:opacity 500ms cubic-bezier(0.22,1,0.36,1); }}
  p span.w.on {{ opacity:1; }}
  p br + span.w {{ }}
  @media (max-width:640px) {{ p {{ font-size:1.875rem; line-height:2.25rem; }} }}
  @media (prefers-reduced-motion: reduce) {{ p span.w {{ opacity:1; transition:none; }} }}
</style></head><body><div class="wrap"><p>{words}</p></div>
<script>
  const ws = Array.from(document.querySelectorAll('span.w'));
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {{ ws.forEach(w => w.classList.add('on')); }}
  else {{
    const io = new IntersectionObserver((entries) => {{
      entries.forEach(e => {{
        if (!e.isIntersecting) return;
        const i = ws.indexOf(e.target);
        setTimeout(() => e.target.classList.add('on'), Math.max(0, i) * 70);
        io.unobserve(e.target);
      }});
    }}, {{ rootMargin: '0px 0px -25% 0px', threshold: 1 }});
    ws.forEach(w => io.observe(w));
  }}
</script></body></html>""", height=270)

# ---------------- benefits ----------------
st.markdown('<div class="wlp-eyebrow caption-3">What the coordinator gets</div>'
            '<h2 class="heading-4" style="color:#0B2540;max-width:680px;margin:8px 0 24px 0">'
            'Fewer wasted crew nights, and no false certainty</h2>', unsafe_allow_html=True)
BENEFITS = [
    ("Real loss told apart from data noise", "Leak recall 0.976 for the rules and 0.994 for the decision tree on held out synthetic data; billing days caught with zero false leak calls by the tree."),
    ("Report floods without overreaction", "In the report flood replay, 10 posts become 3 incidents, confidence stays at 0.40 and the next step is verification first."),
    ("Honest when feeds go stale", "Confidence is capped at 0.45 for a stale feed and 0.30 for an offline one, with the frozen time shown on every card."),
    ("Crews sent within their limits", "The two slots of the only night crew go to the two strongest cases, and a person confirms every assignment."),
]
cols = st.columns(4, gap="medium")
for col, (title, text) in zip(cols, BENEFITS):
    col.markdown(f'<div class="wlp-card"><div class="title-2" style="color:#0B2540">{esc(title)}</div>'
                 f'<div class="body-6" style="color:#33506A;margin-top:8px">{esc(text)}</div></div>',
                 unsafe_allow_html=True)

# ---------------- how it works ----------------
st.markdown('<div class="wlp-section"><div class="wlp-eyebrow caption-3">How it works</div>'
            '<h2 class="heading-4" style="color:#0B2540;margin:8px 0 24px 0">Three steps from raw feeds to a safe decision</h2></div>',
            unsafe_allow_html=True)
STEPS = [
    ("Ingest and validate", "Eight source types are checked against their schemas. Bad rows are rejected with a reason and logged; 28 days of labelled history extend the short starter data."),
    ("Four roles, one fusion policy", "Temporal, hydraulic, citizen reports and impact roles each score every DMA. Seven explicit fusion rules resolve conflicts and set the confidence."),
    ("People decide, the audit remembers", "Each case has an owner and a crew it was sent to. Low confidence needs a human review, and every change lands in an exportable audit trail."),
]
cols = st.columns(3, gap="medium")
for n, (col, (title, text)) in enumerate(zip(cols, STEPS), start=1):
    col.markdown(f'<div class="wlp-card"><span class="wlp-step caption-3">{n}</span>'
                 f'<div class="title-2" style="color:#0B2540">{esc(title)}</div>'
                 f'<div class="body-6" style="color:#33506A;margin-top:8px">{esc(text)}</div></div>',
                 unsafe_allow_html=True)

# ---------------- proof ----------------
st.markdown('<div class="wlp-section"><div class="wlp-eyebrow caption-3">Measured, not promised</div>'
            '<h2 class="heading-4" style="color:#0B2540;margin:8px 0 0 0">Tested the way a control room uses it</h2></div>',
            unsafe_allow_html=True)
st.markdown(
    '<div class="wlp-tiles">'
    '<div class="wlp-tile"><div class="l caption-4">Load test, 50 operators</div><div class="v heading-4">0 errors</div><div class="h caption-5">4,570 requests in 2 minutes on Docker</div></div>'
    '<div class="wlp-tile"><div class="l caption-4">Queue latency</div><div class="v heading-4">11 ms</div><div class="h caption-5">p95 under that load</div></div>'
    '<div class="wlp-tile"><div class="l caption-4">Automated tests</div><div class="v heading-4">108</div><div class="h caption-5">ingest, roles, fusion, cases, UI</div></div>'
    '<div class="wlp-tile"><div class="l caption-4">Invalid ingest</div><div class="v heading-4">6 of 6</div><div class="h caption-5">rows rejected with a reason</div></div>'
    '</div>', unsafe_allow_html=True)

# ---------------- FAQ ----------------
st.markdown('<div class="wlp-section"><div class="wlp-eyebrow caption-3">Questions operators ask</div>'
            '<h2 class="heading-4" style="color:#0B2540;margin:8px 0 16px 0">Frequently asked questions</h2></div>',
            unsafe_allow_html=True)
FAQ = [
    ("Does the platform send crews by itself?", "No. It suggests a crew within its limits. A coordinator assigns every case, and below 0.6 confidence the assignment needs an explicit review confirmation."),
    ("What happens when a pressure sensor stops reporting?", "That DMA runs in degraded mode: confidence is capped, the rank is frozen on the last known reading, and a banner shows how many minutes the feed is late."),
    ("How are viral complaints handled?", "Copies are merged by text similarity and time, translations by area and intent. Social posts carry less weight, and a report spike with flat meters goes to verification first."),
    ("Is the 28 day history real?", "The starter data has four days, so the earlier days are generated and labelled as generated. Because of that, confidence is capped at medium until real history builds up."),
    ("What if a model or role fails?", "The remaining roles are fused and the gap is shown. If fusion itself is down, a simple fallback ranker runs and every item needs manual review."),
    ("Does it blame customers or staff?", "Never. It flags places to investigate, not people. The wording is suspected loss, needs verification or unusual pattern, and connection reviews are shown as a review category only."),
    ("Where does the Bangla alert come from?", "A fixed template filled only from the item's own fields, with the fields it cites listed underneath. No numbers are made up."),
    ("Can the scenarios be replayed?", "Yes, from the System page, the API or the command line, including the report flood and stale pressure replays together."),
]
for q, a in FAQ:
    with st.expander(q):
        st.markdown(a)

# ---------------- risk reversal + final CTA ----------------
st.markdown('<div class="wlp-section wlp-card" style="text-align:left;padding:40px">'
            '<div class="wlp-eyebrow caption-3">Nothing happens without a person</div>'
            '<h2 class="heading-4" style="color:#0B2540;max-width:680px;margin:8px 0 8px 0">'
            'Every action is a human click, logged and reversible</h2>'
            '<p class="body-6" style="color:#33506A;max-width:680px;margin:0 0 16px 0">Cases can be reopened, '
            'false positives are documented with a note, and the full audit exports as CSV.</p></div>',
            unsafe_allow_html=True)
cta("bottom")
st.markdown('<p class="caption-5 wlp-muted" style="margin-top:48px">Synthetic data from the NeuraHack 2026 Data Pack. '
            'Decision support only: no billing, valve or dispatch automation.</p>', unsafe_allow_html=True)
