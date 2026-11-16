import os
import requests
from fastapi import FastAPI, HTTPException
from typing import Literal, Optional
from pydantic import BaseModel, Field
import uvicorn
from dotenv import load_dotenv
import sqlite3
from fastapi.responses import FileResponse # return file instead of json
from fastapi.staticfiles import StaticFiles
import socket

from pathlib import Path    

load_dotenv()


# ------------------------------------------------
# Environment variables

HOST = os.getenv("HOST")
HAPI_PORT = os.getenv("HAPI_PORT")
HAPI_BASE = os.getenv("HAPI_BASE", f"http://{HOST}:{HAPI_PORT}/fhir")
FHIR_JSON = {"Accept": "application/fhir+json", "Content-Type": "application/fhir+json"}
HIS_DB = os.getenv("HIS_DB", "his.sqlite3")


# Local exam codes. 
EXAMS = {
    "BRAIN-MR": {"text": "MRI Brain", "modality": "MR"},
    "BRAIN-CT": {"text": "CT Brain", "modality": "CT"},
}

app = FastAPI(title="HIS Simulator")
app.mount("/static", StaticFiles(directory="static"), name="static")

# --------------------------------
# class definitions

class Patient(BaseModel):
    given: str = Field(min_length=1)
    family: str = Field(min_length=1)
    gender: Literal[
        "male", 
        "female"
        ]
    birth_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")

class Order(BaseModel):
    patient_id: str
    exam_code: Literal[
        "BRAIN-MR", 
        "BRAIN-CT"]
    priority: Literal[
        "routine", 
        "urgent"] = "routine"
    reason: Optional[str] = None
    
    
# -------------------------------------- 
# Helpers 
    
def summarize(patient: dict) -> dict:
    n = (patient.get("name") or [{}])[0]
    return {
        "id": patient["id"],
        "name": f"{' '.join(n.get('given', []))} {n.get('family', '')}".strip(),
        "gender": patient.get("gender", ""),
        "birthDate": patient.get("birthDate", ""),
    }
    

# ---------- HL7 v2 ----------
def esc(s: str) -> str:
    """Escape HL7 delimiters (| ^ ~ \\ &) in text."""
    
    # e.g., When you find |, replace it with \F\
    return (s.replace("\\", "\\E\\").replace("|", "\\F\\").replace("^", "\\S\\")
             .replace("~", "\\R\\").replace("&", "\\T\\"))
    
    
def build_orm(order: dict, patient: dict) -> str:
    """Build an HL7 v2 ORM^O01 (The type of HL7:order message) for the given order and patient."""
    
    now = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S") # now its a string not time obj
    
    # Message Control ID (id for HL7 msg)
    ctrl = f"HIS{order['id']:06d}" # 6 digits -> fill empty with zeros
    
    # Get gender and convert it into HL7 code
    sex = {
        "male": "M", 
        "female": "F"
        }.get(patient.get("gender", ""), "U") # default to unknown if not male or female
    # .get() instead of: patient["gender"], b. if the key value is not found, 
    # it will return the default value "U" instead of raising a KeyError.
    
    # PID-7 uses this format YYYYMMDD  
    dob = (patient.get("birthDate") or "").replace("-", "")
    
    # patient = {
    # "name": [{
    #         "family": "Smith",
    #         "given": ["John"]
    #     }]
    # }
    name = (patient.get("name") or [{}])[0] # json obj
    family = esc(name.get("family", ""))
    
    # convert the list of given names into a single string with " " as separator
    given = esc(" ".join(name.get("given", [])))

    # id for the order
    placer = f"ORD{order['id']:06d}"
    segs = [ # each element in the list is a segment of the HL7 message
        # 1. information about the message itself  
        #    encoding characters: ^ = component separator, ~ = repetition separator, \ = escape character, & = subcomponent separator
        # HIS = Sending application, HOSPITAL_SIM = Sending facility, 
        # MEDBRIDGE = Receiving application, MEDBRIDGE = Receiving facility 
        # time, type of message, control id, Message id, P:  Processing ID HL7 version   
        f"MSH|^~\\&|HIS|HOSPITAL_SIM|MEDBRIDGE|MEDBRIDGE|{now}||ORM^O01|{ctrl}|P|2.5",
        
        # PID-3 (Patient Identifier List) field can contain multiple components, not just the patient ID.
        # Patient ID ^ ^ ^ organization/system that assigned the ID ^ identifier type code (PI: patient identifier)
        # we put ^^^ to put HAPI_FHIRE in the 4th position
        f"PID|1||{patient['id']}^^^HAPIFHIR^PI||{family}^{given}||{dob}|{sex}",
        
        # Patient Visit
        # 1: set id -> thte number of the segment in the message -> we might have multiple PV1 segments in a message 
        # PV1-2 (Patient Class) = O (outpatient) -> not a one who is admitted to the hospital (just visitor for health help)
        "PV1|1|O",
        
        # Order Control (ORC) segment: contains information about the order itself including the order number
        f"ORC|NW|{placer}|||||||{now}",
        # OBR-4 universal service id, OBR-18 placer field 1 (used here for the Accession Number),
        # OBR-24 diagnostic service section = modality. Verify the accession field against your target conformance.
        
        # Observation Request       
        f"OBR|1|{placer}||{order['exam_code']}^{esc(order['exam_text'])}^LOCAL||||||||||||||{order['accession']}"
        f"||||||{EXAMS[order['exam_code']]['modality']}",
    ]
    
    if order.get("reason"):
        segs.append(f"NTE|1||{esc(order['reason'])}")
        
    # Each segment is separated by a carriage return (\r) and the message ends with a carriage return.
    return "\r".join(segs) + "\r"


# -------------------------------------------------
# MLLP

SB, EB, CR = b"\x0b", b"\x1c", b"\r"

def send_mllp(message: str, timeout: float = 5.0) -> str:
    """Send one HL7 message framed with MLLP"""
    with socket.create_connection(
        (MEDBRIDGE_HOST, MEDBRIDGE_PORT), 
        timeout=timeout) as client:
        
        client.sendall(SB + message.encode("utf-8") + EB + CR)
        
        # To guarantee that we receive the entire response
        # TCP is a stream-oriented protocol, meaning that data can be received in chunks of bytes
        
        response = b"" # b -> bytes
        while not response.endswith(EB + CR):
            # 4096 the maximum amount of data to be received at once (buffer size)
            chunk = client.recv(4096)
            if not chunk:
                break
            response += chunk

    # strip() ->  HL7 message framing characters
    # decode() -> convert bytes to string using utf-8 encoding, and replace any invalid characters with a replacement character
    return response.strip(SB + EB + CR).decode("utf-8", "replace")

# --------------------------------------
# Database connection

def db():
    """
    1. open da connection
    2. make sure the orders table exists
    3. make us access values using column names
    4. return the connection
    """
    con=sqlite3.connect(HIS_DB)
    con.row_factory = sqlite3.Row # access values using column names e.g., raw["patient_id"]
    
    # make sure the orders table exists
    con.execute(
        """CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            accession TEXT UNIQUE,
            patient_id TEXT NOT NULL,
            patient_name TEXT NOT NULL,
            exam_code TEXT NOT NULL,
            exam_text TEXT NOT NULL,
            priority TEXT NOT NULL,
            reason TEXT,
            status TEXT NOT NULL,          -- CREATED | QUEUED | ACCEPTED | REJECTED
            last_error TEXT,
            created TEXT NOT NULL,
            hl7 TEXT
        )"""
    )
    
    return con

# --------------------------------------
# endpoints

@app.get("/")
def home():
    return FileResponse("./static/index.html")


# -------------------------------------------------------------------------------------------- 
# Patient endpoints

@app.get("/patients")
def search_patients(name: str):
    response = requests.get(
        f"{HAPI_BASE}/Patient", 
        params={
            "name": name, 
            "_count": 20}, 
        headers=FHIR_JSON, 
        timeout=10)
    
    response.raise_for_status()
    
    return [summarize(e["resource"]) for e in response.json().get("entry", [])]


@app.post("/patients", status_code=201)
def create_patient(p: Patient):
    res = {
        "resourceType": "Patient",
        "name": [
            {"family": p.family.strip(), 
             "given": [p.given.strip()]}
            ],
        "gender": p.gender,
        "birthDate": p.birth_date,
    }
    
    response = requests.post(
        f"{HAPI_BASE}/Patient", 
        json=res, 
        headers=FHIR_JSON, 
        timeout=10)
    
    if response.status_code not in (200, 201):
        raise HTTPException(502, f"HAPI FHIR rejected the patient: {response.text[:300]}")
    
    return summarize(response.json())


# ---------------------------------------------------------------
# Orders endpoint

# @app.get("/orders")
# def list_orders():
#     con = db()
#     rows = con.execute("SELECT * FROM orders").fetchall()
    
#     # dict(row) -> convert sqlite3.Row to py dict
#     return [dict(row) for row in rows] 

@app.get("/orders")
def list_orders(status: Optional[str] = None):
    con = db()
    query  = "SELECT * FROM orders"
    args = () # empty tuple for query args
    
    if status:
        #comma is what makes it a tuple, not the parentheses.
        query, args = query + " WHERE status=?", (status,) 
    
    # con.execute(query, args)
    return [dict(row) for row in con.execute(query + " ORDER BY id DESC", args)]


@app.post("/orders", status_code=201)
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
    
    return {"message": "Order created successfully", "order_id": order_id, "accession": acc}


#----------------------------------------------------------------

@app.get("/exams")
def exams():
    return [{"code": k, **v} for k, v in EXAMS.items()]


if __name__ == "__main__":
    uvicorn.run(
        "app:app", # file_name:app_name (in code) 
        host=HOST,
        port=8001,
        reload=True
    )