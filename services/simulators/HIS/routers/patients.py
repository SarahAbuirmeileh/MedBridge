import requests
from fastapi import APIRouter, HTTPException
from config import HAPI_BASE, FHIR_JSON
from schemas import Patient
from fhir_helpers import summarize

router = APIRouter()

# -------------------------------------------------------------------------------------------- 
# Patient endpoints

@router.get("/patients")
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


@router.post("/patients", status_code=201)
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
