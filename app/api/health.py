from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import text

from app.config import MODEL_VERSION, POLICY_VERSION
from app.core.faults import FAULTS
from app.db import get_db

APP_VERSION = "1.0.0"
router = APIRouter(tags=["ops"])


@router.get("/health")
def health(db=Depends(get_db)):
    """Liveness: the process answers and the DB is reachable. Readiness (data + model loaded) is GET /ready."""
    try:
        db.execute(text("SELECT 1"))
        db_ok = not FAULTS["db"]
    except Exception:
        db_ok = False
    roles = {r: ("down" if FAULTS[r] else "ok") for r in ("temporal", "hydraulic", "reports", "impact", "fusion")}
    status = "ok" if db_ok and all(v == "ok" for v in roles.values()) else "degraded"
    return {"status": status, "db": db_ok, "roles": roles, "faults": dict(FAULTS),
            "time": datetime.now(timezone.utc).isoformat()}


@router.get("/version")
def version():
    return {"api": APP_VERSION, "policy_version": POLICY_VERSION, "model_version": MODEL_VERSION}
