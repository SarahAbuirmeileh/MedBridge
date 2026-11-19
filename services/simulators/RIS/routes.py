import threading
from typing import Optional

from fastapi import APIRouter
from fastapi.responses import FileResponse

from config import BASE_DIR, LIBRARY
from database import db
from notifier import notify_medbridge
from scan_library import describe_case
from scanner import acquire
from schemas import PerformReq

router = APIRouter()



@router.get("/library")
def library(modality: Optional[str] = None):
    if not LIBRARY.is_dir():
        return []
    
    out = []
    for d in sorted(p.name for p in LIBRARY.iterdir() if p.is_dir()):
        info = describe_case(d)
        if info and (not modality or info["modality"] == modality):
            out.append(info)
            
    return out


@router.get("/exams")
def list_exams():
    data = db().execute(
        """
        SELECT * FROM exams 
        ORDER BY (priority='urgent') 
        DESC, id DESC
        """
    )
    rows = [dict(r) for r in data]
    return rows

@router.post("/exams/{exam_id}/perform")
def perform(exam_id: int, req: PerformReq):

    # Simulate the acquisition in the background
    thread = threading.Thread(
        target=acquire,
        args=(exam_id, req.case),
        daemon=True
    )
    thread.start()

    return {"ok": True}


@router.post("/exams/{exam_id}/notify")
def api_notify(exam_id: int):

    notify_medbridge(exam_id)
    return {"ok": True}

