import re

import requests

import config

HDR = {
    "Accept": "application/fhir+json", 
    "Content-Type": "application/fhir+json"
    }
TIMEOUT = 15

# custom exception
class PatientNotFound(Exception):
    pass


# HTTP response validation
def _check(r):
    if r.status_code >= 400:
        raise requests.HTTPError(
            f"{r.request.method} {r.url} -> {r.status_code}: {r.text[:300]}", 
            response=r
            )
    return r

# Extracting the new resource ID
def _id_from(r):
    # AFter creating a patient the servier returns a Location header:
    # Location: http://localhost:8080/fhir/Patient/123/_history/1
    # We want to extract : 123
    m = re.search(r"/[A-Za-z]+/([^/]+)/_history", r.headers.get("Location", ""))
    if m:
        return m.group(1)
    try:
        return r.json()["id"]
    except Exception:
        raise RuntimeError(f"cannot read the new resource id (status {r.status_code})")


# Create a FHIR resource

# resourceType: Tells FHIR what kind of record this is:
# Patient, ServiceRequest, ImagingStudy, Observation ....
# ServiceRequest: A medical service or imaging request
def create(resource: dict) -> str:
    # 1. Read the resource type.
    # 2. Send a POST request to the corresponding FHIR endpoint.
    # 3. Check whether the request succeeded.
    # 4. Extract and return the new resource ID.
    rt = resource["resourceType"]
    return _id_from(
        _check(
            requests.post(
                f"{config.FHIR_BASE}/{rt}",
                json=resource,
                headers=HDR,
                timeout=TIMEOUT
            )
        )
    )

def find_or_create(resource: dict, system: str, value: str) -> str:
    """Idempotent create keyed on an identifier. 
    Search first; If-None-Exist covers a race between two writers."""
    rt = resource["resourceType"]
    b = _check(
        requests.get(
            f"{config.FHIR_BASE}/{rt}", 
            params={"identifier": f"{system}|{value}"},
            headers=HDR, 
            timeout=TIMEOUT)).json()
    
    if b.get("entry"):
        return b["entry"][0]["resource"]["id"]
    
    h = dict(HDR, **{"If-None-Exist": f"identifier={system}|{value}"})
    return _id_from(
                    _check(requests.post(f"{config.FHIR_BASE}/{rt}", 
                                        json=resource, 
                                        headers=h, 
                                        timeout=TIMEOUT))
                    )


def resolve_patient(pid_value: str) -> str:
    # Receive an HL7 PID-3 value and return the corresponding FHIR Patient ID.
    """
    HL7 PID-3 -> FHIR Patient id. Tries identifier, then the logical id. 
    Adapt this to how the HIS stores patients
    
    translates the hospital patient ID (HL7 PID-3) into the corresponding 
    HAPI FHIR Patient ID, allowing other FHIR resources to reference the correct patient.
    
    They might be the same (according to the way HL7 is implemented)
    """
    ident = (
        f"{config.PATIENT_ID_SYSTEM}|{pid_value}"
        if config.PATIENT_ID_SYSTEM
        else pid_value  
    )
    
    b = _check(
        requests.get(f"{config.FHIR_BASE}/Patient", 
                    params={"identifier": ident},
                    headers=HDR, 
                    timeout=TIMEOUT)).json()
    
    if b.get("entry"):
        return b["entry"][0]["resource"]["id"]
    
    r = requests.get(f"{config.FHIR_BASE}/Patient/{pid_value}", headers=HDR, timeout=TIMEOUT)
    if r.status_code == 200:
        return r.json()["id"]
    
    raise PatientNotFound(f"no Patient for PID-3 '{pid_value}'")