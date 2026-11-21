import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).parent

# ------------------------------------------------
# Environment variables

HOST = os.getenv("HOST")
HAPI_PORT = os.getenv("HAPI_PORT")
HAPI_BASE = os.getenv("HAPI_BASE", f"http://{HOST}:{HAPI_PORT}/fhir")
FHIR_JSON = {"Accept": "application/fhir+json", "Content-Type": "application/fhir+json"}
HIS_DB = os.getenv("HIS_DB", "his.sqlite3")
MEDBRIDGE_HOST = os.getenv("MEDBRIDGE_HOST")
MEDBRIDGE_PORT = int(os.getenv("MEDBRIDGE_PORT"))

ORU_PORT = 2577 

# Local exam codes. 
EXAMS = {
    "BRAIN-MR": {"text": "MRI Brain", "modality": "MR"},
    "BRAIN-CT": {"text": "CT Brain", "modality": "CT"},
}
