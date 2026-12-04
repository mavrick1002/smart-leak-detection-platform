import csv
import io
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.cases import service
from app.cases.models import AuditLog, Case
from app.db import get_db

router = APIRouter(prefix="/api", tags=["cases"])


class CaseIn(BaseModel):
    dma_id: str = Field(pattern=r"^DMA-[A-Z]{3}-[0-9]{3}$")
    title: str = Field(max_length=200)
    next_step: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    actor: str = "coordinator"
    wo_id: str | None = None


class ActionIn(BaseModel):
    action: str
    actor: str
    owner: str | None = None
    sent_to: str | None = None
    note: str | None = Field(default=None, max_length=1000)
    confirm_review: bool = False


FIELDS = ("case_id", "dma_id", "title", "status", "owner", "sent_to", "next_step", "confidence", "wo_id")
AUDIT_FIELDS = ("ts", "entity_type", "entity_id", "case_id", "actor", "action", "from_status", "to_status", "note")


def iso(dt: datetime | None) -> str | None:
    """SQLite drops tzinfo; all stored times are UTC, so emit an explicit Z."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat().replace("+00:00", "Z")


def to_dict(c: Case) -> dict:
    d = {k: getattr(c, k) for k in FIELDS}
    d["created_at"], d["updated_at"] = iso(c.created_at), iso(c.updated_at)
    d["allowed_actions"] = list(service.TRANSITIONS.get(c.status, {}))
    return d


def audit_dict(r: AuditLog) -> dict:
    d = {k: getattr(r, k) for k in AUDIT_FIELDS}
    d["details"] = json.loads(r.details_json) if r.details_json else None
    return d


@router.post("/cases")
def create_case(body: CaseIn, db=Depends(get_db)):
    try:
        return to_dict(service.create_case(db, **body.model_dump()))
    except service.TransitionError as e:
        raise HTTPException(409, str(e))


@router.get("/cases")
def list_cases(status: str | None = None, db=Depends(get_db)):
    q = db.query(Case)
    if status:
        q = q.filter(Case.status == status)
    return [to_dict(c) for c in q.order_by(Case.created_at.desc())]


@router.get("/cases/{case_id}")
def get_case(case_id: str, db=Depends(get_db)):
    c = db.get(Case, case_id)
    if not c:
        raise HTTPException(404, "case not found")
    return to_dict(c)


@router.post("/cases/{case_id}/action")
def act(case_id: str, body: ActionIn, db=Depends(get_db)):
    try:
        return to_dict(service.apply_action(db, case_id, **body.model_dump()))
    except LookupError:
        raise HTTPException(404, "case not found")
    except service.TransitionError as e:
        raise HTTPException(409, str(e))


@router.get("/cases/{case_id}/audit")
def case_audit(case_id: str, db=Depends(get_db)):
    rows = db.query(AuditLog).filter(AuditLog.case_id == case_id).order_by(AuditLog.id)
    return [audit_dict(r) for r in rows]


@router.get("/audit")
def all_audit(limit: int = 200, db=Depends(get_db)):
    """Whole audit trail: cases, work orders (Scenario E), scenario replays."""
    rows = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(max(1, min(limit, 2000)))
    return [audit_dict(r) for r in rows]


@router.get("/audit/export")
def export_audit(db=Depends(get_db)):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([*AUDIT_FIELDS, "details"])
    for r in db.query(AuditLog).order_by(AuditLog.id):
        w.writerow([getattr(r, k) or "" for k in AUDIT_FIELDS] + [r.details_json or ""])
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=audit.csv"})
