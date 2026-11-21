
import os
from dotenv import load_dotenv

load_dotenv()

MLLP_PORT = int(os.getenv("MLLP_PORT"))

# RIS and ORU connections
RIS_HOST = os.getenv("RIS_HOST")
RIS_PORT = int(os.getenv("RIS_PORT"))

ORU_HOST = os.getenv("ORU_HOST")
ORU_PORT = int(os.getenv("ORU_PORT"))

HOST = os.getenv("HOST")

# FHIR
FHIR_BASE = os.getenv("FHIR_BASE").rstrip("/")

# Orthanc
ORTHANC_URL = os.getenv("ORTHANC_URL").rstrip("/")

ORTHANC_AUTH = (
    (os.getenv("ORTHANC_USERNAME"), os.getenv("ORTHANC_PASSWORD"))
    if os.getenv("ORTHANC_USERNAME")
    else None
)

# Inference service
INFERENCE_URL = os.getenv("INFERENCE_URL").rstrip("/")

# Database
DB_PATH = os.getenv("MEDBRIDGE_DB")

# Identifier systems
ACCESSION_SYSTEM = "urn:medbridge:accession"
DICOM_UID_SYSTEM = "urn:dicom:uid"
MODEL_SYSTEM = "urn:medbridge:model"
LOCAL_CODES = "urn:medbridge:codes"

PATIENT_ID_SYSTEM = os.getenv("PATIENT_ID_SYSTEM")

# Processing configuration
POLL_SECONDS = float(os.getenv("POLL_SECONDS"))
MAX_ATTEMPTS = int(os.getenv("MAX_ATTEMPTS"))
PENDING_TIMEOUT_S = int(os.getenv("PENDING_TIMEOUT_S"))

STRICT_PATIENT_CHECK = os.getenv("STRICT_PATIENT_CHECK") == "1"
HIS_URL = "http://localhost:8001" 