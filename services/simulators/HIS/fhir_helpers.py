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
