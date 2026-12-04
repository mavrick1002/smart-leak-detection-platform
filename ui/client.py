"""Thin API client + shared helpers for the Streamlit UI.

If the API is unreachable, `get` returns the last good response (cached per process) so every page
keeps showing a read-only snapshot.
"""
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests
import streamlit as st

# 127.0.0.1, not localhost: on Windows "localhost" tries IPv6 first and adds ~2s per connection.
API = os.getenv("API_URL", "http://127.0.0.1:8000")               # used by the UI server
PUBLIC_API = os.getenv("PUBLIC_API_URL", "http://localhost:8000")  # used by the browser (links)
DATA_DIR = Path(os.getenv("DATA_DIR", "Data_Pack"))
BD_OFFSET = timedelta(hours=6)


@st.cache_resource
def _snapshots() -> dict:
    return {}


def get(path: str, timeout: float = 5):
    """Returns (data, live)."""
    try:
        r = requests.get(API + path, timeout=timeout)
        r.raise_for_status()
        data = r.json()
        _snapshots()[path] = data
        return data, True
    except Exception:
        return _snapshots().get(path), False


def post(path: str, payload: dict | None = None, timeout: float = 30):
    try:
        r = requests.post(API + path, json=payload or {}, timeout=timeout)
        try:
            body = r.json() if r.content else {}
        except ValueError:
            body = {"detail": r.text[:200]}
        return r.status_code, body
    except Exception as e:
        return 503, {"detail": f"API unreachable: {e}"}


def show_banners() -> dict | None:
    """Top-of-page banners from GET /api/status (contract rule 4). Returns the status payload."""
    status, live = get("/api/status")
    if not live:
        st.error("⚠️ API unreachable: showing the last cached snapshot (READ-ONLY, actions disabled)")
    for b in (status or {}).get("banners", []):
        {"error": st.error, "warning": st.warning}.get(b.get("level"), st.info)(b["text"])
    return status


def fmt_ts(ts) -> str:
    """'2025-12-01 14:32 UTC (20:32 BD)'. All data timestamps are UTC; Bangladesh = UTC+6."""
    if not ts or (isinstance(ts, float) and pd.isna(ts)):
        return "—"
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return str(ts)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(timezone.utc)
    return f"{dt:%Y-%m-%d %H:%M} UTC ({dt + BD_OFFSET:%H:%M} BD)"


@st.cache_data
def read_sample(name: str) -> pd.DataFrame:
    p = DATA_DIR / "samples" / name
    return pd.read_csv(p) if p.exists() else pd.DataFrame()


def crews_df() -> pd.DataFrame:
    return read_sample("crews.csv")


def footer(item_or_status: dict | None) -> None:
    d = item_or_status or {}
    st.caption(f"as of {fmt_ts(d.get('as_of'))} · policy {d.get('policy_version', '-')} · "
               f"model {d.get('model_version', '-')} · times in UTC with Bangladesh time (UTC+6) · "
               "wording: suspected loss / needs verification / unusual pattern")
