import logging
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from app.core.faults import FAULTS, set_fault

router = APIRouter(tags=["ops"])
log = logging.getLogger("nrw.admin")


class FaultIn(BaseModel):
    role: Literal["temporal", "hydraulic", "reports", "impact", "fusion", "db"]
    down: bool


@router.get("/api/admin/faults")
def get_faults():
    return FAULTS


@router.post("/api/admin/faults")
def post_fault(body: FaultIn):
    snapshot = set_fault(body.role, body.down)
    log.warning("fault_toggled", extra={"event": "fault_toggled", "role": body.role, "down": body.down})
    return snapshot
