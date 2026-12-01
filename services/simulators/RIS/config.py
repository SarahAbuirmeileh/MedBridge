import os
from pathlib import Path
from dotenv import load_dotenv


load_dotenv()

# project root (one level above the ris package) so LIBRARY and static/ resolve as before
BASE_DIR = Path(__file__).resolve().parent.parent
HOST = os.getenv("HOST")
MLLP_PORT = int(os.getenv("RIS_MLLP_PORT")) 
MEDBRIDGE_HOST = os.getenv("MEDBRIDGE_HOST")
MEDBRIDGE_PORT = int(os.getenv("MEDBRIDGE_PORT"))
ORTHANC_HOST = os.getenv("ORTHANC_HOST")
ORTHANC_PORT = int(os.getenv("ORTHANC_PORT"))
ORTHANC_DICOM_PORT = int(os.getenv("ORTHANC_DICOM_PORT"))
DB_PATH = os.getenv("RIS_DB")

LIB_BASE_DIR = Path(__file__).resolve().parent
LIBRARY = Path(LIB_BASE_DIR / os.getenv("SCAN_LIBRARY"))  # one sub-folder per case, containing *.dcm
NOTIFY = os.getenv("NOTIFY_MEDBRIDGE") == "1"
SEND_MODE = os.getenv("SEND_MODE")   # Data type -> dicom

ORTHANC_AET = os.getenv("ORTHANC_AET")
RIS_AET = os.getenv("RIS_AET")
ORTHANC_REST = os.getenv("ORTHANC_REST")

SCAN_SECONDS = 3
