import requests
from fastapi import HTTPException
from config import HAPI_BASE, FHIR_JSON
from database import db
from hl7_v2 import build_orm, ack_code
from mllp import send_mllp

def dispatch(order_id: int) -> dict:
    """
    Send (or re-send) an order to MedBridge and record the outcome
    dispatch: send an order to another system.
    """
    
    con = db()
    row = con.execute(
        "SELECT * FROM orders WHERE id=?", 
        (order_id,)).fetchone()
    
    if not row:
        raise HTTPException(404, "Order not found")
    
    order = dict(row)
    req = requests.get(
        f"{HAPI_BASE}/Patient/{order['patient_id']}", 
        headers=FHIR_JSON, 
        timeout=10
        )
    # Check if http request was successful
    req.raise_for_status()
    
    # if we have the message already, use it, otherwise build a new one
    # May be we send the msg but we lost connection before the ACK, so we do not want to rebuild the msg again with new id
    msg = order["hl7"] or build_orm(order, req.json())  # re-send the SAME message (same control id)
    
    try:
        code = ack_code(send_mllp(msg))
        status, err = (
            ("ACCEPTED", None)
            if code == "AA"
            else ("REJECTED", f"ACK code '{code}'")
        )
        
    except OSError as e:
        status, err = "QUEUED", f"MedBridge unreachable: {e}"
    
    con.execute("UPDATE orders SET status=?, last_error=?, hl7=? WHERE id=?", (status, err, msg, order_id))
    con.commit()
    
    # Retrieve and return the updated order
    return dict(con.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone())
