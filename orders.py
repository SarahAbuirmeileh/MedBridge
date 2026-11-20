"""
ORM handling (the logic of your draft, plus FHIR and state).

HIS: Sends new imaging orders.
MedBridge: Validates the order, creates the corresponding FHIR resource, saves its state,
and forwards it.
RIS: Receives the imaging order and sends status updates back to MedBridge.
"""

import time
import requests
import config
import db
import fhir_client as fhir
from hl7_utils import ack_result, comp, f, make_ack, segments, send_mllp


def forward_to_ris(msg: str):
    """
    forward from HIS -> RIS
    (ack_code, text) from the RIS. 
    Unreachable RIS -> AE so the HIS can send again later."""
    try:
        # Establish a connection with RIS
        reply = send_mllp(msg, config.RIS_HOST, config.RIS_PORT)
    
    except OSError as e:
        return "AE", f"RIS unreachable ({e.__class__.__name__})"
    
    return ack_result(reply)


def service_request(order: dict, orc, obr) -> dict:
    # Convert the imaging order information into a FHIR ServiceRequest resource
    return {
        "resourceType": "ServiceRequest",
        "status": "active",
        "intent": "order",
        "identifier": [ # used to identify the order
            {
                "type": {
                    "coding": [{"system": "http://terminology.hl7.org/CodeSystem/v2-0203", 
                                "code": "ACSN"}]
                    },
                "system": config.ACCESSION_SYSTEM, 
                "value": order["accession"]
            },
        ] 
        + (
            [{"system": "urn:medbridge:placer-order", 
              "value": order["placer"]}] if order["placer"] else []
           ),
        "code": {
            "coding": [{"system": config.LOCAL_CODES, 
                        "code": order["service_code"],
                        "display": order["service_text"]}], 
            "text": order["service_text"]},
        "subject": {"reference": f"Patient/{order['patient_ref']}"},
    }


def accept_new_order(msg: str, seg: dict) -> dict:
    """ Validated NW HL7 order -> create FHIR ServiceRequest + local order row. 
    Idempotent on the accession number."""
    
    pid, orc, obr, msh = seg["PID"], seg["ORC"], seg["OBR"], seg["MSH"]
    accession = f(obr, 18)
    existing = db.query("SELECT * FROM orders WHERE accession=?", (accession,))
    
    if existing:
        return existing[0]
    
    pid_value = comp(f(pid, 3), 1)
    order = {
        "accession": accession,
        "pid_value": pid_value,
        "placer": comp(f(orc, 2), 1), 
        "filler": comp(f(orc, 3), 1),
        "service_code": comp(f(obr, 4), 1) or "UNKNOWN", 
        "service_text": comp(f(obr, 4), 2) or comp(f(obr, 4), 1),
        "pid_raw": next(l for l in msg.replace("\n", "\r").split("\r") if l.startswith("PID")),
        "sender_app": f(msh, 2), 
        "sender_fac": f(msh, 3),
    }
    order["patient_ref"] = fhir.resolve_patient(pid_value)
    order["servicerequest_id"] = fhir.find_or_create(service_request(order, orc, obr),
                                                     config.ACCESSION_SYSTEM, accession)
    cols = list(order) + ["created_at"]
    db.execute(f"INSERT OR IGNORE INTO orders({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
               [*order.values(), time.time()])
    
    return db.query("SELECT * FROM orders WHERE accession=?", (accession,))[0]


def handle_message(msg: str) -> str:
    # This handles the HL7 msgs, whether they are from HIS or RIS
    seg = segments(msg)
    msh, pid, orc, obr = seg.get("MSH"), seg.get("PID"), seg.get("ORC"), seg.get("OBR")
    
    # AA: Application Accept.
    # AE: Application Error.
    # AR: Application Reject.
    if not msh or f(msh, 8).split("^")[0] != "ORM":
        return make_ack(msg, "AR", f"Unsupported message type {f(msh, 8)}")
    
    if not (pid and orc and obr):
        return make_ack(msg, "AE", "ORM needs PID, ORC and OBR")
    
    accession = f(obr, 18)
    if not accession:
        return make_ack(msg, "AE", "Accession Number missing (OBR-18)")
    
    if not comp(f(pid, 3), 1):
        return make_ack(msg, "AE", "Patient id missing (PID-3)")

    control = f(orc, 1)
    if control == "NW": # new order from the HIS
        # Order of work: FHIR first (idempotent), RIS second. If either step fails we answer AE, the HIS
        # re-sends, and nothing is duplicated: the ServiceRequest is found by accession and the
        # `forwarded` flag stops a second forward to the RIS.
        try:
            order = accept_new_order(msg, seg)
        except fhir.PatientNotFound as e:
            print(f"[NW] {accession} rejected: {e}")
            return make_ack(msg, "AE", str(e))
        
        except requests.RequestException as e:
            print(f"[NW] {accession} FHIR error: {e}")
            return make_ack(msg, "AE", "FHIR server error, please retry")
        
        if order["forwarded"]:
            print(f"[NW] {accession} duplicate, already forwarded")
            return make_ack(msg, "AA", "duplicate order, already processed")
        
        code, text = forward_to_ris(msg)
        if code in ("AA", "CA"):
            db.execute("UPDATE orders SET forwarded=1 WHERE accession=?", (accession,))
            
        print(f"[NW] {accession} -> ServiceRequest/{order['servicerequest_id']}, RIS: {code} {text}")
        return make_ack(msg, code, text)
   
    if control == "SC": # status change from the RIS
        db.execute("UPDATE orders SET exam_status=? WHERE accession=?", (f(orc, 5), accession))
        print(f"[SC] {accession} status {f(orc, 5)}")
        return make_ack(msg, "AA")
    
    return make_ack(msg, "AR", f"Order control {control} not supported")
