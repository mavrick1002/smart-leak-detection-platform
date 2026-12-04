"""Case state machine + audit (owner: Person B).

Contract with Person A: record_audit(session, *, entity_type, entity_id, action, actor, from_status=None,
to_status=None, note=None, details=None, case_id=None, ts=None) -> int, and reset_cases(session).
When A records a work order closing (Scenario E), the active case for that work order / DMA is moved
to `resolved` (owner kept) and a coordinator still closes it: humans own every case.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.cases.models import AuditLog, Case
from app.core.metrics import AUDIT_EVENTS, CASE_EVENTS

log = logging.getLogger("nrw.cases")

# Below this confidence, assigning a crew needs an explicit human-review confirmation.
REVIEW_THRESHOLD = 0.6

TRANSITIONS: dict[str, dict[str, str]] = {
    "open":         {"assign": "assigned", "escalate": "escalated", "mark_false_positive": "closed"},
    "assigned":     {"acknowledge": "acknowledged", "reassign": "assigned", "escalate": "escalated"},
    "acknowledged": {"start": "in_progress", "escalate": "escalated", "mark_false_positive": "closed"},
    "in_progress":  {"resolve": "resolved", "escalate": "escalated", "mark_false_positive": "closed"},
    "escalated":    {"assign": "assigned", "resolve": "resolved"},
    "resolved":     {"close": "closed", "reopen": "open"},
    "closed":       {"reopen": "open"},
}
ACTIVE_STATUSES = ("open", "assigned", "acknowledged", "in_progress", "escalated", "resolved")


class TransitionError(ValueError):
    pass


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def record_audit(
    session: Session,
    *,
    entity_type: str,
    entity_id: str,
    action: str,
    actor: str,
    from_status: str | None = None,
    to_status: str | None = None,
    note: str | None = None,
    details: dict | None = None,
    case_id: str | None = None,
    ts: str | None = None,
) -> int:
    row = AuditLog(ts=ts or _now_iso(), case_id=case_id, entity_type=entity_type, entity_id=entity_id,
                   action=action, actor=actor, from_status=from_status, to_status=to_status, note=note,
                   details_json=json.dumps(details, ensure_ascii=False, default=str) if details else None)
    session.add(row)
    session.flush()
    AUDIT_EVENTS.labels(entity_type=entity_type, action=action).inc()
    log.info("audit_event", extra={"event": "audit", "entity_type": entity_type, "entity_id": entity_id,
                                   "case_id": case_id, "action": action, "from_status": from_status,
                                   "to_status": to_status, "actor": actor})
    if entity_type == "work_order" and to_status == "closed":
        _sync_case_with_closed_work_order(session, entity_id, details or {}, ts)
    return row.id


def _sync_case_with_closed_work_order(session: Session, wo_id: str, details: dict, ts: str | None) -> None:
    case = (session.query(Case).filter(Case.wo_id == wo_id, Case.status.in_(ACTIVE_STATUSES)).first()
            or (session.query(Case).filter(Case.dma_id == details.get("dma_id"),
                                           Case.status.in_(ACTIVE_STATUSES)).first()
                if details.get("dma_id") else None))
    if case is None or case.status == "resolved":
        return
    frm, case.status = case.status, "resolved"
    case.wo_id = case.wo_id or wo_id
    note = (f"{wo_id} closed ({details.get('resolution_code') or 'no code'}) at {details.get('closed_at') or ts}; "
            "owner kept; awaiting coordinator close")
    record_audit(session, entity_type="case", entity_id=case.case_id, case_id=case.case_id,
                 action="work_order_closed", actor="system:work_order_sync", from_status=frm,
                 to_status="resolved", note=note, details={"wo_id": wo_id, "owner": case.owner})
    CASE_EVENTS.labels(action="work_order_closed").inc()


def reset_cases(session: Session) -> None:
    """Called by Person A's /api/reset: wipe cases and the audit trail."""
    session.query(AuditLog).delete()
    session.query(Case).delete()


def create_case(db: Session, dma_id, title, next_step, confidence, actor, wo_id=None) -> Case:
    existing = db.query(Case).filter(Case.dma_id == dma_id, Case.status.in_(ACTIVE_STATUSES)).first()
    if existing:
        raise TransitionError(f"{existing.case_id} is already active for {dma_id} (status {existing.status})")
    case = Case(case_id=f"CASE-{db.query(Case).count() + 1:04d}", dma_id=dma_id, title=title,
                next_step=next_step, confidence=confidence, wo_id=wo_id, status="open")
    db.add(case)
    record_audit(db, entity_type="case", entity_id=case.case_id, case_id=case.case_id, action="create",
                 actor=actor, to_status="open", details={"dma_id": dma_id, "wo_id": wo_id, "confidence": confidence})
    CASE_EVENTS.labels(action="create").inc()
    db.commit()
    db.refresh(case)
    return case


def apply_action(db: Session, case_id, action, actor, owner=None, sent_to=None, note=None,
                 confirm_review=False) -> Case:
    """owner = accountable role/person (e.g. crew_lead_night); sent_to = crew doing the work (e.g. CREW-N1)."""
    case = db.get(Case, case_id)
    if case is None:
        raise LookupError(case_id)
    allowed = TRANSITIONS.get(case.status, {})
    if action not in allowed:
        raise TransitionError(f"'{action}' not allowed from '{case.status}'")
    if action in ("assign", "reassign"):
        if not owner:
            raise TransitionError("owner is required to assign")
        if (case.confidence or 0) < REVIEW_THRESHOLD and not confirm_review:
            raise TransitionError("Low confidence: human review confirmation required (no auto-dispatch)")
        case.owner, case.sent_to = owner, (sent_to or owner)
        note = f"sent_to={case.sent_to}; owner={case.owner}" + (f"; {note}" if note else "")
    if action == "mark_false_positive" and not note:
        raise TransitionError("a note explaining the false positive is required")
    frm, case.status = case.status, allowed[action]
    record_audit(db, entity_type="case", entity_id=case_id, case_id=case_id, action=action, actor=actor,
                 from_status=frm, to_status=case.status, note=note)
    CASE_EVENTS.labels(action=action).inc()
    db.commit()
    db.refresh(case)
    return case
