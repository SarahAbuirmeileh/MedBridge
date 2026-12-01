from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from config import OHIF_VIEWER_URL
from database import set_stage

router = APIRouter()


class StageUpdate(BaseModel):
    accession: str
    stage: Literal["SCANNED", "AI_RUNNING"]   # READY only arrives through the ORU
    study_uid: str | None = None


@router.post("/internal/order-status")
def order_status(u: StageUpdate):
    """Called by MedBridge when a scan arrives and when the AI starts."""
    if not set_stage(u.accession, u.stage, study_uid=u.study_uid):
        raise HTTPException(404, f"unknown accession {u.accession}")
    return {"ok": True}


@router.get("/config")
def front_config():
    return {"ohif_viewer_url": OHIF_VIEWER_URL}