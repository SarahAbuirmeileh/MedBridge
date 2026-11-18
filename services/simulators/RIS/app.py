import uvicorn
import os
from dotenv import load_dotenv
from pathlib import Path
import sqlite3
from fastapi import FastAPI, HTTPException
from contextlib import asynccontextmanager
import re
import socket
import socketserver
import requests
from typing import Optional
import pydicom
from pydicom.uid import generate_uid
from pydantic import BaseModel


load_dotenv()

BASE_DIR = Path(__file__).parent
HOST = os.getenv("HOST")
MLLP_PORT = int(os.getenv("RIS_MLLP_PORT")) 
MEDBRIDGE_HOST = os.getenv("MEDBRIDGE_HOST")
MEDBRIDGE_PORT = int(os.getenv("MEDBRIDGE_PORT"))
ORTHANC_HOST = os.getenv("ORTHANC_HOST")
ORTHANC_PORT = int(os.getenv("ORTHANC_PORT"))
DB_PATH = os.getenv("RIS_DB")

LIBRARY = Path(BASE_DIR / os.getenv("SCAN_LIBRARY"))  # one sub-folder per case, containing *.dcm
NOTIFY = os.getenv("NOTIFY_MEDBRIDGE") == "1"
SEND_MODE = os.getenv("SEND_MODE")   # Data type -> dicom

ORTHANC_AET = os.getenv("ORTHANC_AET")
RIS_AET = os.getenv("RIS_AET")

SCAN_SECONDS = 3

# ---------- MLLP framing ----------

SB, EB, CR = b"\x0b", b"\x1c", b"\r"

# ---------- storage ----------

def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute(
        """CREATE TABLE IF NOT EXISTS exams (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            accession TEXT UNIQUE NOT NULL,
            placer TEXT, patient_id TEXT, family TEXT, given TEXT, dob TEXT, sex TEXT,
            exam_code TEXT, exam_text TEXT, modality TEXT, priority TEXT, reason TEXT,
            status TEXT NOT NULL,        -- RECEIVED | ACQUIRING | COMPLETED | FAILED
            error TEXT, scan_case TEXT,
            notify TEXT, notify_error TEXT,   -- NULL | SENT | FAILED
            received TEXT, completed TEXT
        )"""
    )
    return con

def now_utc():
    return datetime.now(timezone.utc)

# -------------------------------------
# HL7 helpers

# to decode the received HL7 msg
_UNESC = {
    "F": "|", 
    "S": "^", 
    "R": "~", 
    "T": "&", 
    "E": "\\"
    }

def unesc(s: str) -> str:
    # convert HL7 characters to their original data
    # From regular expression lib
    return re.sub(
        # \\ -> \
        # () -> define a group
        # [] -> single element from the content 
        r"\\([FSRTE])\\", # pattern
        
        # lambda -> anonymous fun
        # m.group(1) -> the letter, e.g., F L ....
        lambda m: _UNESC[m.group(1)], # replacement
        
        s # original string which we want to find the re
    )
    
def esc(s: str) -> str:
    return (
        s.replace("\\", "\\E\\")
        .replace("|", "\\F\\")
        .replace("^", "\\S\\")
        .replace("~", "\\R\\")
        .replace("&", "\\T\\")
        )


def ack(ctrl: str, code: str, text: str = "") -> str:
    ts = now_utc().strftime("%Y%m%d%H%M%S")

    s = (
        f"MSH|^~\\&|RIS|HOSPITAL_SIM|MEDBRIDGE|MEDBRIDGE|"
        f"{ts}||ACK|RIS{ts}|P|2.5\r"
        f"MSA|{code}|{ctrl}"
    )

    return s + (f"|{esc(text)}" if text else "") + "\r"


def field(parts, i, comp=None):
    """
    extract a specific field or component from an HL7 message.
    """
    v = parts[i] if len(parts) > i else ""
    if comp is not None:
        c = v.split("^")
        v = c[comp] if len(c) > comp else ""
    return unesc(v)


def process_orm(msg: str) -> str:
    """Parse an incoming ORM^O01 (new order), store it, return the ACK text."""
    # 1. Parse incoming HL7 segments
    # parses an HL7 message into a dictionary where each segment (MSH, PID, ORC)
    # is a key and its fields, separated by |, are stored as a list.
    segs = {}
    # we put \n b. someone may send the msg separated by \n instead of \r
    for line in msg.replace("\n", "\r").split("\r"):
        if len(line) >= 3 and line[:3] not in segs:
            segs[line[:3]] = line.split("|")
            
    #  2. Validate MSH segment
    msh = segs.get("MSH")
    if not msh:
        return ack("", "AR", "No MSH segment")
    
    # 3. Extract message control ID
    ctrl = field(msh, 9)
    if field(msh, 8, 0) != "ORM":
        return ack(ctrl, "AR", f"Unsupported message type {field(msh, 8)}")
    
    # 4. Validate message type
    if field(msh, 8, 0) != "ORM":
        return ack(ctrl, "AR", f"Unsupported message type {field(msh, 8)}")

    # 5. Retrieve required segments
    orc, obr, pid = segs.get("ORC"), segs.get("OBR"), segs.get("PID")

    if not (orc and obr and pid):
        return ack(ctrl, "AE", "ORM needs PID, ORC and OBR")

    # 6. Validate order control
    if field(orc, 1) != "NW":
        return ack(ctrl, "AR", f"Order control {field(orc, 1)} not supported (only NW)")

    # 7. Validate accession number
    accession = field(obr, 18)

    if not accession:
        return ack(ctrl, "AE", "Accession Number missing (OBR-18)")

    # 8. Extract optional segments
    tq1 = segs.get("TQ1", [])
    nte = segs.get("NTE", [])

    # 9. Extract examination and patient information
    row = (
        accession,
        field(orc, 2),
        field(pid, 3, 0),
        field(pid, 5, 0),
        field(pid, 5, 1),
        field(pid, 7),
        field(pid, 8),
        field(obr, 4, 0),
        field(obr, 4, 1),
        field(obr, 24),
        "urgent" if field(tq1, 9) in ("A", "S") else "routine",
        field(nte, 3),
        "RECEIVED",
        now_utc().isoformat(),
    )

    # 10. Store the order in SQLite
    try:
        con = db()
        con.execute(
            "INSERT INTO exams (accession, placer, patient_id, family, given, dob, sex, exam_code, exam_text,"
            " modality, priority, reason, status, received) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            row
        )
        
        con.commit()    
        return ack(ctrl, "AA")
    
    except sqlite3.IntegrityError:
        return ack(ctrl, "AA", "Duplicate order ignored")  # idempotent: same accession already known



# --------------------------------------
# classes


class OrmHandler(socketserver.BaseRequestHandler):
# 	Handle each connection and process incoming HL7 messages
    def handle(self):
        # Outer loop: receive all TCP data
        # The inner one: process all complete HL7 msg
        
        # To receive the data from MLLP as bytes
        # We cannot guarantee that the whole msg is received at once
        buf = b""

        while True:
            # We want to continue receiving the data as log as the MedBridge is sending
            # not just after sending the 1st msg
            chunk = self.request.recv(4096)

            if not chunk:
                # If we did not receive bytes b the connection has closed
                return

            buf += chunk

            while EB + CR in buf:
                # The loop b we might have more than one complete msg -> more than EB+CR
                
                # frame is everything before the end og the msg (EB+CR) 
                # e.g., SB + MSG
                frame, buf = buf.split(EB + CR, 1)

                # The HL7 msg that we want to send it back as a response to MedBridge
                reply = process_orm(
                    frame.lstrip(SB).decode("utf-8", "replace")
                )

                self.request.sendall(
                    SB + reply.encode("utf-8") + EB + CR
                )


class MllpServer(socketserver.ThreadingTCPServer):
# Listen for incoming TCP connections
# Configure our TCP connection
    allow_reuse_address = True
    daemon_threads = True


# -------------------------------------
# MLLP


def send_mllp(
    message: str, 
    host: str, 
    port: int, 
    timeout: float = 5.0) -> str:
    
    # To send a response to MEdBridge and recive it's response back
    
    with socket.create_connection(
        (host, port), 
        timeout=timeout
        ) as s:
        
        s.sendall(
            SB + message.encode("utf-8") + EB + CR
            )
        
        buf = b""
        while not buf.endswith(EB + CR):
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk
            
    return buf.strip(SB + EB + CR).decode("utf-8", "replace")


# ---------- scan library ----------
_lib_cache: dict = {}

def case_files(case: str):
    d = (LIBRARY / case).resolve()

    if LIBRARY.resolve() not in d.parents or not d.is_dir():
        raise HTTPException(404, "Unknown case")

    return sorted(
        p for p in d.rglob("*")
        if p.is_file() and p.suffix.lower() == ".dcm"
    )


# --------------------------------
# scan library

# We put the summary of DICOM data
_lib_cache: dict = {}

def case_files(case: str): # case -> this imaging data (1 scan)
    """
    Retrieve all DICOM files for a given case.
    """
    # LIBRARY : The path for our dicom folder data
    
    # MAke the path -> absolute path
    case_absolute_path = (LIBRARY / case).resolve()

    if LIBRARY.resolve() not in case_absolute_path.parents or not case_absolute_path.is_dir():
        # The 1st condition to make sure that the case path is in the Library not outside it
        # 2nd: Check if the path is a directory and exits
        raise HTTPException(404, "Unknown case")

    # Return all files recursively, sorted by path
    return sorted(
        p for p in case_absolute_path.rglob("*")
        if p.is_file()
    )


def describe_case(case: str) -> Optional[dict]:
    # Check if it's in the cache
    if case in _lib_cache:
        return _lib_cache[case]

    files = case_files(case)

    if not files:
        return None

    # in the series we put the UID for each series
    series, modality = set(), ""

    for f in files:
        # B. we just want to read the metadata not the whole image data
        h = pydicom.dcmread(f, stop_before_pixels=True)

        series.add(str(h.get("SeriesInstanceUID", "")))
        modality = modality or str(h.get("Modality", ""))

    _lib_cache[case] = {
        "case": case,
        "modality": modality,
        "series": len(series),
        "images": len(files)
    }

    return _lib_cache[case]


# --------------------------------
# the "scanner" simulator

def relabel(case: str, examination_details: dict):
    
    # A Study represents the entire imaging examination (e.g., a brain MRI), 
    #   a Series represents a specific group of images within that examination (e.g., T1 or T2 images).

    # Generate deterministic UIDs for this examination
    def uid(*   parts):
        return generate_uid(
            # *parts variable number of arguments
            entropy_srcs=[examination_details["accession"], *parts]
        )

    # Find all DICOM files in the selected case
    files = case_files(case)

    if not files:
        raise HTTPException(404, "No DICOM files in case")

    # Prepare the new study information
    now = now_utc()
    study_uid = uid("study")

    # All modified dicom files
    out = []

    # Map the patient's sex to valid DICOM values
    sex = examination_details.get("sex", "")

    if sex not in ("M", "F", "O"):
        sex = ""

    # Process every DICOM instance
    for f in files:

        dicom_file = pydicom.dcmread(f)

        # Check that the selected case matches the requested modality
        # If doctor requestes MRI we should send MRI
        if examination_details.get("modality") and str(dicom_file.get("Modality", "")) != examination_details["modality"]:
            raise HTTPException(400, "Modality mismatch")

        # Patient identity
        dicom_file.PatientID = examination_details.get("patient_id", "")
        dicom_file.PatientName = (
            f'{examination_details.get("family", "")}^{examination_details.get("given", "")}'
        )
        dicom_file.PatientBirthDate = examination_details.get("dob", "")
        dicom_file.PatientSex = sex

        # Examination identity
        dicom_file.AccessionNumber = examination_details["accession"]
        dicom_file.StudyDescription = examination_details.get("exam_text", "")
        dicom_file.RequestedProcedureDescription = examination_details.get("exam_text", "")
        dicom_file.StudyID = examination_details["accession"]

        # Study date and time
        dicom_file.StudyDate = now.strftime("%Y%m%d")
        dicom_file.StudyTime = now.strftime("%H%M%S")

        # Institution
        dicom_file.InstitutionName = "HOSPITAL_SIM"

        # Generate new DICOM UIDs
        dicom_file.StudyInstanceUID = study_uid

        dicom_file.SeriesInstanceUID = uid(
            "series",
            str(dicom_file.get("SeriesInstanceUID", ""))
        )

        dicom_file.SOPInstanceUID = uid(
            "sop",
            str(dicom_file.get("SOPInstanceUID", ""))
        )

        # Update Frame of Reference UID if present
        if "FrameOfReferenceUID" in dicom_file:
            dicom_file.FrameOfReferenceUID = uid(
                "frame",
                str(dicom_file.FrameOfReferenceUID)
            )

        # Keep the file metadata consistent with the dataset
        if getattr(dicom_file, "file_meta", None):
            dicom_file.file_meta.MediaStorageSOPInstanceUID = dicom_file.SOPInstanceUID

        out.append(dicom_file)

    return out, study_uid


# --------------------------------------
# API

# @asynccontextmanager
# async def lifespan(_):
#     db()
#     srv = MllpServer(("0.0.0.0", MLLP_PORT), OrmHandler)
#     threading.Thread(target=srv.serve_forever, daemon=True).start()
#     print(f"RIS MLLP listener on {MLLP_PORT}")
#     yield
#     srv.shutdown()
#     srv.server_close()

# app = FastAPI(title="MedBridge RIS Simulator", lifespan=lifespan)

# @app.get("/exams")
# def list_exams():
#     data = db().execute(
#         """
#         SELECT * FROM exams 
#         ORDER BY (priority='urgent') 
#         DESC, id DESC
#         """
#     )
#     rows = [dict(r) for r in data]
#     return rows



if __name__ == "__main__":
    uvicorn.run(
        "app:app", # file_name:app_name (in code) 
        host=HOST,
        port=8002,
        reload=True
    )
