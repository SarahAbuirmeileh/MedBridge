import uvicorn
import os
from dotenv import load_dotenv
from pathlib import Path
import sqlite3
import re
import socket
import socketserver
import requests
from typing import Optional
import pydicom
from pydicom.uid import generate_uid
from pydantic import BaseModel
from pynetdicom import AE, evt
import time
import threading
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from datetime import datetime, timezone


load_dotenv()

BASE_DIR = Path(__file__).parent
HOST = os.getenv("HOST")
MLLP_PORT = int(os.getenv("RIS_MLLP_PORT")) 
MEDBRIDGE_HOST = os.getenv("MEDBRIDGE_HOST")
MEDBRIDGE_PORT = int(os.getenv("MEDBRIDGE_PORT"))
ORTHANC_HOST = os.getenv("ORTHANC_HOST")
ORTHANC_PORT = int(os.getenv("ORTHANC_PORT"))
ORTHANC_DICOM_PORT = int(os.getenv("ORTHANC_DICOM_PORT"))
DB_PATH = os.getenv("RIS_DB")

LIBRARY = Path(BASE_DIR / os.getenv("SCAN_LIBRARY"))  # one sub-folder per case, containing *.dcm
NOTIFY = os.getenv("NOTIFY_MEDBRIDGE") == "1"
SEND_MODE = os.getenv("SEND_MODE")   # Data type -> dicom

ORTHANC_AET = os.getenv("ORTHANC_AET")
RIS_AET = os.getenv("RIS_AET")
ORTHANC_REST = os.getenv("ORTHANC_REST")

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

# ---------------------------------------
# Store to Orthanc
# We have 2 moods, according to env var SEND_MODE : rest/dicom

def store_dicom(DICOM_files):
    # Store DICOM into Orthanc using DICOM network communication protocol (C-STORE)
    # AE (Application Entity): Identifies our application in DICOM network communication.
    ae = AE(ae_title=RIS_AET)

    # THese lines stell Orthanc that we want to create a connection
    # That allows us to store CT & MRI
    # CT images
    ae.add_requested_context(
        "1.2.840.10008.5.1.4.1.1.2"
    )
    # MRI images
    ae.add_requested_context(
        "1.2.840.10008.5.1.4.1.1.4"
    )

    # Establish a connection with Orthanc
    assoc = ae.associate(
        ORTHANC_HOST,
        ORTHANC_DICOM_PORT,
        ae_title=ORTHANC_AET
    )

    if not assoc.is_established:
        raise RuntimeError("Could not connect to Orthanc")

    try:
        for DICOM_instance in DICOM_files:
            status = assoc.send_c_store(DICOM_instance)

            if status is None or status.Status != 0x0000:
                raise RuntimeError("DICOM C-STORE failed")

    finally:
        assoc.release()


def store_rest(datasets):
    # Storing DICOM to Orthanc using HTTP (REST API)
    for DICOM_file in datasets:
        
        # Empty buffer to store dicom file
        buf = io.BytesIO()
        # DICOM_file -> is a py obj, we want to convert it into actual dicom representation
        # buf -> is where we want to save the DICOM file
        # write_like_original -> write using pydicom's standard 
        DICOM_file.save_as(buf, write_like_original=False)

        response = requests.post(
            f"{ORTHANC_REST}/instances",
            data=buf.getvalue(),
            timeout=30
        )

        response.raise_for_status()

# ------------------------------------
# Notify MedBridge

def status_message(examination: dict) -> str:
    # Construct HL7 msg to tell MedBridge that the examination jas been completed
    ts = now_utc().strftime("%Y%m%d%H%M%S")
    sex = examination["sex"] or "U"
    
    return "\r".join([
        f"MSH|^~\\&|RIS|HOSPITAL_SIM|MEDBRIDGE|MEDBRIDGE|{ts}||ORM^O01|RIS{examination['id']:06d}C|P|2.5",
        f"PID|1||{examination['patient_id']}^^^HAPIFHIR^PI||{esc(examination['family'])}^{esc(examination['given'])}||{examination['dob']}|{sex}",
        # ORC-1 SC = status changed, ORC-5 CM = completed (HL7 tables 0119 / 0038 - verify), ORC-3 = filler order no.
        f"ORC|SC|{examination['placer']}|RIS{examination['id']:06d}||CM",
        f"OBR|1|{examination['placer']}|RIS{examination['id']:06d}|{examination['exam_code']}^{esc(examination['exam_text'])}^LOCAL"
        f"||||||||||||||{examination['accession']}",
    ]) + "\r"


def notify_medbridge(exam_id: int):
    # Send the HL7 msg to MedBridge
    con = db()
    examination = dict(
        con.execute(
            "SELECT * FROM exams WHERE id=?", 
            (exam_id,)).fetchone()
        )
    
    try:
        reply = send_mllp(status_message(examination), MEDBRIDGE_HOST, MEDBRIDGE_PORT)
        
        # Get the code using Regular Expression 
        # MSA\| -> The beginning of the segment
        # (\w+): \w -> word character, + -> nore than one element, () -> capturing group
        m = re.search(r"MSA\|(\w+)", reply)
        ok = bool(m) and m.group(1) == "AA"
        
        res = ("SENT", None) if ok else (
            "FAILED",
            f"MedBridge replied {m.group(1) if m else 'no MSA'}"
        )
        
    except OSError as e:
        res = ("FAILED", f"MedBridge unreachable: {e}")
        
    con.execute(
                "UPDATE exams SET notify=?, notify_error=? WHERE id=?", 
                (*res, exam_id)
            )
    con.commit()
    

def acquire(exam_id: int, case: str):
    con = db()

    examination = dict(
        con.execute(
            "SELECT * FROM exams WHERE id=?",
            (exam_id,)
        ).fetchone()
    )

    try:
        time.sleep(SCAN_SECONDS)

        dataset, _ = relabel(case, examination)

        (store_rest if SEND_MODE == "rest" else store_dicom)(dataset)

        con.execute(
            "UPDATE exams SET status='COMPLETED', error=NULL, completed=? WHERE id=?",
            (now_utc().isoformat(), exam_id)
        )

        con.commit()

    except Exception as e:  # noqa: BLE001 - surfaced in the UI
        con.execute(
            "UPDATE exams SET status='FAILED', error=? WHERE id=?",
            (str(e)[:300], exam_id)
        )

        con.commit()
        return

    if NOTIFY:
        notify_medbridge(exam_id)

# --------------------------------------
# API

# starting and stopping the application's background services safely
# We want out sys to run these 2 simultaneously : 
# HTTP -> revieved from frontend 
# MLLP -> for HL7 
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Thr fun define what happen during the life time of the FastAPI, 
    # before accepting req, while running, and when the app shout down
    
    # Before yield -> start up
    # after yield -> shout down
    
    # When system starts: 
    # 1. make DB connection
    # 2. MLLP for HL& recieving 
    # 3. Background thread to keep MLLP server running 
    
    db()
    # To receive HL7 from MedBridge
    server = MllpServer(
        ("0.0.0.0", MLLP_PORT),
        OrmHandler
    )

    # Create background thread
    # To make FastAPI & MLLP server run simultaneously (to not block each other)
    thread = threading.Thread(
        target=server.serve_forever, # Pass the fun itself to the thread
        daemon=True
    )
    thread.start() 

    try:
        # Now start handling req.s
        yield

    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        
        
# Tell FastAPI to use "lifespan"        
app = FastAPI(title="RIS Simulator", lifespan=lifespan)


class PerformReq(BaseModel):
    case: str


@app.get("/exams")
def list_exams():
    data = db().execute(
        """
        SELECT * FROM exams 
        ORDER BY (priority='urgent') 
        DESC, id DESC
        """
    )
    rows = [dict(r) for r in data]
    return rows


@app.get("/library")
def library(modality: Optional[str] = None):
    if not LIBRARY.is_dir():
        return []
    
    out = []
    for d in sorted(p.name for p in LIBRARY.iterdir() if p.is_dir()):
        info = describe_case(d)
        if info and (not modality or info["modality"] == modality):
            out.append(info)
            
    return out


@app.post("/exams/{exam_id}/perform")
def perform(exam_id: int, req: PerformReq):

    # Simulate the acquisition in the background
    thread = threading.Thread(
        target=acquire,
        args=(exam_id, req.case),
        daemon=True
    )
    thread.start()

    return {"ok": True}


@app.post("/exams/{exam_id}/notify")
def api_notify(exam_id: int):

    notify_medbridge(exam_id)
    return {"ok": True}


@app.get("/")
def page():
    return FileResponse(BASE_DIR / "static" / "radiology.html")

if __name__ == "__main__":
    uvicorn.run(
        "app:app", # file_name:app_name (in code) 
        host=HOST,
        port=8002,
        reload=True
    )
