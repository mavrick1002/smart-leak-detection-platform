"""Entry point of the operator UI:  streamlit run ui/main.py

Sets the page config and the water theme once, then routes to the pages.
"""
import streamlit as st

from theme import apply_theme

st.set_page_config(page_title="NRW Command", page_icon="💧", layout="wide")
apply_theme()

with st.sidebar:
    st.markdown('<div class="caption-3 wlp-eyebrow" style="margin:8px 0 4px 0">NRW command</div>'
                '<div class="title-3" style="color:#0B2540">Water loss prioritization</div>'
                '<div class="caption-5 wlp-muted" style="margin-top:4px">Decision support for a city water utility '
                'control room. Synthetic data.</div>', unsafe_allow_html=True)

pages = [
    st.Page("pages/0_Overview.py", title="Overview", url_path="overview", default=True),
    st.Page("app.py", title="Priority queue", url_path="queue"),
    st.Page("pages/1_DMA_Detail.py", title="DMA detail", url_path="DMA_Detail"),
    st.Page("pages/2_Map.py", title="Map", url_path="Map"),
    st.Page("pages/3_Cases.py", title="Cases", url_path="Cases"),
    st.Page("pages/4_System.py", title="System", url_path="System"),
]
st.navigation(pages).run()
