from datetime import datetime, timezone
from typing import Optional

import requests
from fastapi import APIRouter, HTTPException
from config import HAPI_BASE, FHIR_JSON, EXAMS
from database import db
from dispatch import dispatch
from fhir_helpers import summarize
from schemas import Order

router = APIRouter()

# ---------------------------------------------------------------
# Orders endpoint

# @app.get("/orders")
# def list_orders():
#     con = db()
#     rows = con.execute("SELECT * FROM orders").fetchall()
    
#     # dict(row) -> convert sqlite3.Row to py dict
#     return [dict(row) for row in rows] 

@router.get("/orders")
def list_orders(status: Optional[str] = None):
    con = db()
    query  = "SELECT * FROM orders"
    args = () # empty tuple for query args
    
    if status:
        #comma is what makes it a tuple, not the parentheses.
        query, args = query + " WHERE status=?", (status,) 
    
    # con.execute(query, args)
    return [dict(row) for row in con.execute(query + " ORDER BY id DESC", args)]


@router.post("/orders", status_code=201)
def create_order(order: Order):
    req = requests.get(
        f"{HAPI_BASE}/Patient/{order.patient_id}", 
        headers=FHIR_JSON, 
        timeout=10
        )
    
    if req.status_code == 404:
        raise HTTPException(404, "Patient not found in HAPI FHIR")
    
    req.raise_for_status()
    patient = summarize(req.json())
    
    con = db()
    cursor = con.execute(
        "INSERT INTO orders (patient_id, patient_name, exam_code, exam_text, priority, reason, status, created)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (order.patient_id, patient["name"], order.exam_code, EXAMS[order.exam_code]["text"], order.priority, order.reason,
         "CREATED", datetime.now(timezone.utc).isoformat()),
    )
    order_id = cursor.lastrowid
    acc = f"ACC{datetime.now(timezone.utc):%Y%m%d}{order_id:05d}"
    
    con.execute("UPDATE orders SET accession=? WHERE id=?", (acc, order_id))
    con.commit()
    
    # FIX: this call was missing, so the order stayed "CREATED" forever.
    # dispatch() sends the HL7 ORM over MLLP and updates the status (ACCEPTED | REJECTED | QUEUED)
    return dispatch(order_id)



@router.post("/orders/{order_id}/resend")
def resend(order_id: int):
    return dispatch(order_id)
