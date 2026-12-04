"""Startup helpers (call ensure_loaded() from the FastAPI startup/lifespan hook)."""
from __future__ import annotations

import logging

from sqlalchemy import func, select

from app import models as M
from app.db import init_db, session_scope

log = logging.getLogger("nrw.bootstrap")


def ensure_loaded() -> dict:
    """Create tables and load the baseline once (idempotent)."""
    init_db()
    from app.fusion.ranker import build_queue
    from app.roles.temporal import get_tree
    get_tree()  # train/load the tree at startup, not on the first request
    with session_scope() as s:
        if (s.scalar(select(func.count()).select_from(M.Dma)) or 0) > 0:
            build_queue()  # warm the cache
            return {"status": "already_loaded"}
        from app.ingest.loader import load_baseline
        counts = load_baseline(s)
    build_queue()      # warm the cache so the first burst of requests is served from memory
    log.info("startup_loaded", extra={"event": "startup_loaded", "counts": counts})
    return {"status": "loaded", "counts": counts}


def reset_all() -> dict:
    """Wipe ingested data (and B's cases via reset_cases) and reload the baseline."""
    from app.cases.service import reset_cases
    from app.core import state
    from app.ingest.loader import clear_all, load_baseline
    init_db()
    with session_scope() as s:
        clear_all(s)
        reset_cases(s)
        counts = load_baseline(s)
    state.bump("reset")
    return {"status": "ok", "loaded": counts}
