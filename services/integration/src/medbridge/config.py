"""Runtime settings, read from the environment (and a .env file if present).

Defaults match the README, so the service starts with no .env for a local setup.
"""

import os

from dotenv import load_dotenv

load_dotenv()


def _str(name: str, default: str) -> str:
    return os.getenv(name) or default


def _int(name: str, default: int) -> int:
    raw = os.getenv(name)
    try:
        return int(raw) if raw else default
    except ValueError:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from None


def _float(name: str, default: float) -> float:
    raw = os.getenv(name)
    try:
        return float(raw) if raw else default
    except ValueError:
        raise ValueError(f"{name} must be a number, got {raw!r}") from None


# MLLP listener (HIS/RIS talk to this)
MLLP_PORT = _int("MLLP_PORT", 2575)

# RIS and ORU connections
RIS_HOST = _str("RIS_HOST", "127.0.0.1")
RIS_PORT = _int("RIS_PORT", 2576)
ORU_HOST = _str("ORU_HOST", "127.0.0.1")
ORU_PORT = _int("ORU_PORT", 2577)

# FHIR
FHIR_BASE = _str("FHIR_BASE", "http://localhost:8080/fhir").rstrip("/")

# Orthanc
ORTHANC_URL = _str("ORTHANC_URL", "http://localhost:8042").rstrip("/")
ORTHANC_AUTH = (os.getenv("ORTHANC_USERNAME"), os.getenv("ORTHANC_PASSWORD")) if os.getenv("ORTHANC_USERNAME") else None

# Inference service
INFERENCE_URL = _str("INFERENCE_URL", "http://localhost:8000").rstrip("/")

# HIS (best-effort progress notifications)
HIS_URL = _str("HIS_URL", "http://localhost:8001").rstrip("/")

# Database
DB_PATH = _str("MEDBRIDGE_DB", "medbridge.db")

# Identifier systems
ACCESSION_SYSTEM = "urn:medbridge:accession"
DICOM_UID_SYSTEM = "urn:dicom:uid"
MODEL_SYSTEM = "urn:medbridge:model"
LOCAL_CODES = "urn:medbridge:codes"

PATIENT_ID_SYSTEM = os.getenv("PATIENT_ID_SYSTEM")

# Processing configuration
POLL_SECONDS = _float("POLL_SECONDS", 2.0)
MAX_ATTEMPTS = _int("MAX_ATTEMPTS", 5)
PENDING_TIMEOUT_S = _int("PENDING_TIMEOUT_S", 600)

STRICT_PATIENT_CHECK = os.getenv("STRICT_PATIENT_CHECK") == "1"
