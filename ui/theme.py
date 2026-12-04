"""Water themed visual system for the operator UI.

Follows .claude/skills/landing-page-design (Part B): one typeface (Manrope, with Noto Sans Bengali only as
the fallback for Bangla glyphs), Tailwind type scale through named text styles, spacing tokens, Tailwind
radii with the nested radius rule, flat backgrounds, gradient only on hero heading text, one easing curve.
"""
from __future__ import annotations

import html

import streamlit as st

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Manrope:wght@400;500;600;700&family=Noto+Sans+Bengali:wght@400;500;600&display=swap');

:root {
  --font: 'Manrope', 'Noto Sans Bengali', system-ui, sans-serif;
  --ink: #0B2540;           /* deep water */
  --ink-2: #33506A;
  --muted: #5F7891;
  --water: #0F6CBD;         /* primary */
  --water-2: #1C8FD6;
  --teal: #0E8C84;
  --bg: #F3F8FC;
  --surface: #FFFFFF;
  --tint: #E7F1F9;
  --line: #D3E2EE;
  --amber: #B45309;
  --amber-tint: #FDF3E6;
  --red: #B42318;
  --red-tint: #FDECEA;
  --teal-tint: #E3F4F2;
  --ease: cubic-bezier(0.22, 1, 0.36, 1);
}

/* ---------- typeface ---------- */
.stApp { font-family: var(--font); background: var(--bg); }
.stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp h5, .stApp h6, .stApp p, .stApp li, .stApp label,
.stApp button p, .stApp input, .stApp textarea, .stApp [data-testid="stMetricValue"],
.stApp [data-testid="stMetricLabel"] p, .stApp [data-testid="stSidebarNavLink"] span {
  font-family: var(--font) !important;
}
.stApp h1, .stApp h2, .stApp h3, .stApp h4 { text-wrap: balance; letter-spacing: -0.01em; }
.stApp p, .stApp li { text-wrap: pretty; }
em, i { font-style: normal; }

/* ---------- named text styles (Tailwind scale) ---------- */
.stApp .heading-1 { font-size: 3.75rem !important; line-height: 1 !important; font-weight: 600 !important; }
.stApp .heading-2 { font-size: 3rem !important; line-height: 1 !important; font-weight: 600 !important; }
.stApp .heading-3 { font-size: 2.25rem !important; line-height: 2.5rem !important; font-weight: 600 !important; }
.stApp .heading-4 { font-size: 1.875rem !important; line-height: 2.25rem !important; font-weight: 600 !important; }
.stApp .heading-5 { font-size: 1.5rem !important; line-height: 2rem !important; font-weight: 600 !important; }
.stApp .heading-6 { font-size: 1.25rem !important; line-height: 1.75rem !important; font-weight: 600 !important; }
.stApp .title-2 { font-size: 1.125rem !important; line-height: 1.75rem !important; font-weight: 500 !important; }
.stApp .title-3 { font-size: 1rem !important; line-height: 1.5rem !important; font-weight: 500 !important; }
.stApp .title-4 { font-size: 0.875rem !important; line-height: 1.25rem !important; font-weight: 500 !important; }
.stApp .body-2 { font-size: 1rem !important; line-height: 1.5rem !important; font-weight: 500 !important; }
.stApp .body-3 { font-size: 1rem !important; line-height: 1.5rem !important; font-weight: 400 !important; }
.stApp .body-5 { font-size: 0.875rem !important; line-height: 1.25rem !important; font-weight: 500 !important; }
.stApp .body-6 { font-size: 0.875rem !important; line-height: 1.25rem !important; font-weight: 400 !important; }
.stApp .button-md { font-size: 1rem !important; line-height: 1.5rem !important; font-weight: 600 !important; }
.stApp .caption-3 { font-size: 0.75rem !important; line-height: 1rem !important; font-weight: 600 !important; }
.stApp .caption-4 { font-size: 0.75rem !important; line-height: 1rem !important; font-weight: 500 !important; }
.stApp .caption-5 { font-size: 0.75rem !important; line-height: 1rem !important; font-weight: 400 !important; }

/* Streamlit's own headings snapped to the scale */
.stApp h1 { font-size: 2.25rem !important; line-height: 2.5rem !important; font-weight: 600 !important; color: var(--ink); }
.stApp h2 { font-size: 1.875rem !important; line-height: 2.25rem !important; font-weight: 600 !important; color: var(--ink); }
.stApp h3 { font-size: 1.5rem !important; line-height: 2rem !important; font-weight: 600 !important; color: var(--ink); }

/* ---------- chrome ---------- */
[data-testid="stAppDeployButton"] { display: none; }
[data-testid="stHeader"] { background: transparent; }
.block-container { padding-top: 3rem; padding-bottom: 5rem; max-width: 1280px; }
[data-testid="stSidebar"] { background: var(--tint); border-right: 1px solid var(--line); }
[data-testid="stSidebarNavLink"] { border-radius: 0.5rem; transition: background-color 300ms var(--ease); }
[data-testid="stSidebarNavLink"]:hover { background: #D9EAF6; }
[data-testid="stSidebarNavLink"][aria-current="page"] { background: var(--surface); box-shadow: 0 1px 2px rgba(11,37,64,.08); }
[data-testid="stSidebarNavLink"][aria-current="page"] span { color: var(--water) !important; font-weight: 600; }

/* ---------- buttons: 8px / 12px padding, full state set ---------- */
.stApp button[kind="secondary"], .stApp button[kind="primary"], .stApp [data-testid="stBaseButton-secondary"],
.stApp [data-testid="stBaseButton-primary"], .stApp [data-testid="stBaseButton-secondaryFormSubmit"] {
  padding: 8px 12px; border-radius: 0.5rem; border: 1px solid var(--line); background: var(--surface);
  color: var(--ink); transition: transform 300ms var(--ease), background-color 300ms var(--ease), border-color 300ms var(--ease);
}
.stApp [data-testid="stBaseButton-secondary"]:hover, .stApp [data-testid="stBaseButton-secondaryFormSubmit"]:hover {
  background: var(--tint); border-color: var(--water); color: var(--water); transform: translateY(-1px);
}
.stApp button:active { transform: scale(0.98); }
.stApp button:focus-visible, .stApp a:focus-visible { outline: 2px solid var(--water); outline-offset: 2px; }
.stApp button:disabled { opacity: .5; transform: none; }

/* ---------- primary call to action ---------- */
.stApp [data-testid="stMain"] [data-testid="stPageLink"] { width: fit-content !important; }
.stApp [data-testid="stMain"] [data-testid="stPageLink-NavLink"] {
  display: inline-flex; width: fit-content; padding: 8px 12px; border-radius: 0.5rem; background: var(--water);
  border: 1px solid var(--water); transition: transform 300ms var(--ease), background-color 300ms var(--ease);
}
.stApp [data-testid="stMain"] [data-testid="stPageLink-NavLink"] span,
.stApp [data-testid="stMain"] [data-testid="stPageLink-NavLink"] p { color: #FFFFFF !important; font-weight: 600 !important; font-size: 1rem !important; }
.stApp [data-testid="stMain"] [data-testid="stPageLink-NavLink"]:hover { background: #0B5A9E; transform: translateY(-1px); }
.stApp [data-testid="stMain"] [data-testid="stPageLink-NavLink"]:active { transform: scale(0.98); }

/* ---------- cards ---------- */
.stApp [data-testid="stVerticalBlockBorderWrapper"]:has(> div > [class*="st-key-qcard-"]) {
  background: var(--surface); border: 1px solid var(--line) !important; border-radius: 1rem; padding: 24px;
  box-shadow: 0 1px 2px rgba(11,37,64,.04), 0 8px 24px rgba(11,37,64,.04);
  transition: transform 500ms var(--ease), box-shadow 500ms var(--ease);
}
.stApp [data-testid="stVerticalBlockBorderWrapper"]:has(> div > [class*="st-key-qcard-"]):hover {
  transform: translateY(-2px); box-shadow: 0 2px 4px rgba(11,37,64,.06), 0 16px 32px rgba(11,37,64,.07);
}
.stApp [data-testid="stVerticalBlockBorderWrapper"] > div[style*="border"] { border-radius: 1rem; }
[data-testid="stAlert"] > div { border-radius: 0.75rem; }
[data-testid="stExpander"] details { border-radius: 0.75rem; border-color: var(--line); background: var(--surface); }
[data-testid="stMetricValue"] { font-size: 1.875rem !important; line-height: 2.25rem !important; font-weight: 600 !important; color: var(--ink); }
[data-testid="stMetricLabel"] p { font-size: 0.875rem !important; font-weight: 500 !important; color: var(--muted) !important; }
[data-testid="stProgress"] > div > div > div > div { background-color: var(--water) !important; }

/* ---------- product components ---------- */
.wlp-eyebrow { color: var(--water); letter-spacing: .04em; text-transform: uppercase; }
.wlp-hero h1, .wlp-hero-title {
  max-width: 680px; margin: 8px 0 12px 0; padding: 0;
  background: linear-gradient(90deg, #0B2540 0%, #1C8FD6 100%);
  -webkit-background-clip: text; background-clip: text; color: transparent !important;
}
.wlp-sub { max-width: 680px; color: var(--ink-2); margin: 0; }
.wlp-tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(176px, 1fr)); gap: 16px; margin: 24px 0 32px 0; }
.wlp-tile { background: var(--surface); border: 1px solid var(--line); border-radius: 1rem; padding: 16px 24px; }
.wlp-tile .v { color: var(--ink); margin-top: 4px; }
.wlp-tile .l { color: var(--muted); }
.wlp-tile .h { color: var(--muted); margin-top: 4px; }
.wlp-tile.alert { border-color: #F2C9A0; background: var(--amber-tint); }
.wlp-chip { display: inline-flex; align-items: center; padding: 2px 8px; margin: 0 4px 4px 0; border-radius: 9999px;
  background: var(--tint); color: var(--water); border: 1px solid #CFE3F3; }
.wlp-chip.amber { background: var(--amber-tint); color: var(--amber); border-color: #F2D3AE; }
.wlp-chip.red { background: var(--red-tint); color: var(--red); border-color: #F5C2BD; }
.wlp-chip.teal { background: var(--teal-tint); color: var(--teal); border-color: #BFE3DF; }
.wlp-chip.slate { background: #EEF2F6; color: var(--ink-2); border-color: #D9E1E9; }
.wlp-rank { display: inline-flex; align-items: center; justify-content: center; min-width: 40px; height: 40px; padding: 0 8px;
  border-radius: 0.75rem; background: var(--ink); color: #FFFFFF; margin-right: 12px; }
.wlp-section { margin: 80px 0 0 0; }
.wlp-card { background: var(--surface); border: 1px solid var(--line); border-radius: 1rem; padding: 24px; height: 100%; }
.wlp-card .k { color: var(--water); }
.wlp-step { display: inline-flex; width: 32px; height: 32px; border-radius: 9999px; align-items: center; justify-content: center;
  background: var(--water); color: #FFFFFF; margin-bottom: 12px; }
.wlp-muted { color: var(--muted); }

@media (max-width: 640px) {
  .stApp .heading-1 { font-size: 2.25rem !important; line-height: 2.5rem !important; }
  .stApp .heading-2 { font-size: 1.875rem !important; line-height: 2.25rem !important; }
  .block-container { padding-left: 16px; padding-right: 16px; }
  .stApp [data-testid="stVerticalBlockBorderWrapper"]:has(> div > [class*="st-key-qcard-"]) { padding: 16px; }
}
@media (prefers-reduced-motion: reduce) {
  * { transition: opacity 200ms var(--ease) !important; transform: none !important; }
}
</style>
"""


def apply_theme() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def esc(text) -> str:
    return html.escape(str(text))


def page_header(eyebrow: str, title: str, subtitle: str | None = None) -> None:
    """Console page header: gradient heading text (hero rule), capped at 680px."""
    sub = f'<p class="wlp-sub body-3">{esc(subtitle)}</p>' if subtitle else ""
    st.markdown(f'<div class="wlp-hero"><div class="wlp-eyebrow caption-3">{esc(eyebrow)}</div>'
                f'<h1 class="heading-3">{esc(title)}</h1>{sub}</div>', unsafe_allow_html=True)


def tiles(items: list[dict]) -> None:
    """items: {label, value, hint?, alert?}"""
    cells = "".join(
        f'<div class="wlp-tile{" alert" if it.get("alert") else ""}"><div class="l caption-4">{esc(it["label"])}</div>'
        f'<div class="v heading-4">{esc(it["value"])}</div>'
        + (f'<div class="h caption-5">{esc(it["hint"])}</div>' if it.get("hint") else "") + "</div>"
        for it in items)
    st.markdown(f'<div class="wlp-tiles">{cells}</div>', unsafe_allow_html=True)


def chips(values, tone: str = "") -> str:
    return "".join(f'<span class="wlp-chip caption-4 {tone}">{esc(v)}</span>' for v in values)
