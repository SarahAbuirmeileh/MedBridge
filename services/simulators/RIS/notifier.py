import re

from config import MEDBRIDGE_HOST, MEDBRIDGE_PORT
from database import db
from hl7_utils import status_message
from mllp import send_mllp

# ------------------------------------
# Notify MedBridge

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
