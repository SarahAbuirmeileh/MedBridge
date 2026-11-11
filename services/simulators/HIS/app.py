import os
import requests
from fastapi import FastAPI, HTTPException
from typing import Literal, Optional
from pydantic import BaseModel, Field
import uvicorn
from dotenv import load_dotenv

load_dotenv()

HOST = os.getenv("HOST")
HAPI_PORT = os.getenv("HAPI_PORT")
HAPI_BASE = os.getenv("HAPI_BASE", f"http://{HOST}:{HAPI_PORT}/fhir")
FHIR_JSON = {"Accept": "application/fhir+json", "Content-Type": "application/fhir+json"}


app = FastAPI(title="Hospital Information System (HIS) Simulator")

class Patient(BaseModel):
    given: str = Field(min_length=1)
    family: str = Field(min_length=1)
    gender: Literal[
        "male", 
        "female"
        ]
    birth_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


    
    
def summarize(patient: dict) -> dict:
    n = (patient.get("name") or [{}])[0]
    return {
        "id": patient["id"],
        "name": f"{' '.join(n.get('given', []))} {n.get('family', '')}".strip(),
        "gender": patient.get("gender", ""),
        "birthDate": patient.get("birthDate", ""),
    }
    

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



if __name__ == "__main__":
    uvicorn.run(
        "app:app", # file_name:app_name (in code) 
        host=HOST,
        port=8001,
        reload=True
    )