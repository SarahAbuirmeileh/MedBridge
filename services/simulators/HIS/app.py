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