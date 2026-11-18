import re
import sqlite3

from database import db
from utils import now_utc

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
