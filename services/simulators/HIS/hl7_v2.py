from datetime import datetime, timezone
from config import EXAMS
from database import set_stage

# ---------- HL7 v2 ----------
def esc(s: str) -> str:
    """Escape HL7 delimiters (| ^ ~ \\ &) in text."""
    
    # e.g., When you find |, replace it with \F\
    return (s.replace("\\", "\\E\\").replace("|", "\\F\\").replace("^", "\\S\\")
             .replace("~", "\\R\\").replace("&", "\\T\\"))
    
    
def build_orm(order: dict, patient: dict) -> str:
    """Build an HL7 v2 ORM^O01 (The type of HL7:order message) for the given order and patient."""
    
    now = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S") # now its a string not time obj
    
    # Message Control ID (id for HL7 msg)
    ctrl = f"HIS{order['id']:06d}" # 6 digits -> fill empty with zeros
    
    # Get gender and convert it into HL7 code
    sex = {
        "male": "M", 
        "female": "F"
        }.get(patient.get("gender", ""), "U") # default to unknown if not male or female
    # .get() instead of: patient["gender"], b. if the key value is not found, 
    # it will return the default value "U" instead of raising a KeyError.
    
    # PID-7 uses this format YYYYMMDD  
    dob = (patient.get("birthDate") or "").replace("-", "")
    
    # patient = {
    # "name": [{
    #         "family": "Smith",
    #         "given": ["John"]
    #     }]
    # }
    name = (patient.get("name") or [{}])[0] # json obj
    family = esc(name.get("family", ""))
    
    # convert the list of given names into a single string with " " as separator
    given = esc(" ".join(name.get("given", [])))

    # id for the order
    placer = f"ORD{order['id']:06d}"
    segs = [ # each element in the list is a segment of the HL7 message
        # 1. information about the message itself  
        #    encoding characters: ^ = component separator, ~ = repetition separator, \ = escape character, & = subcomponent separator
        # HIS = Sending application, HOSPITAL_SIM = Sending facility, 
        # MEDBRIDGE = Receiving application, MEDBRIDGE = Receiving facility 
        # time, type of message, control id, Message id, P:  Processing ID HL7 version   
        f"MSH|^~\\&|HIS|HOSPITAL_SIM|MEDBRIDGE|MEDBRIDGE|{now}||ORM^O01|{ctrl}|P|2.5",
        
        # PID-3 (Patient Identifier List) field can contain multiple components, not just the patient ID.
        # Patient ID ^ ^ ^ organization/system that assigned the ID ^ identifier type code (PI: patient identifier)
        # we put ^^^ to put HAPI_FHIRE in the 4th position
        f"PID|1||{patient['id']}^^^HAPIFHIR^PI||{family}^{given}||{dob}|{sex}",
        
        # Patient Visit
        # 1: set id -> thte number of the segment in the message -> we might have multiple PV1 segments in a message 
        # PV1-2 (Patient Class) = O (outpatient) -> not a one who is admitted to the hospital (just visitor for health help)
        "PV1|1|O",
        
        # Order Control (ORC) segment: contains information about the order itself including the order number
        f"ORC|NW|{placer}|||||||{now}",
        # OBR-4 universal service id, OBR-18 placer field 1 (used here for the Accession Number),
        # OBR-24 diagnostic service section = modality. Verify the accession field against your target conformance.
        
        # TQ1-9 priority (HL7 table 0485: R routine, A ASAP). Verify the codes for your conformance statement.
        f"TQ1|1||||||||{'A' if order['priority'] == 'urgent' else 'R'}",
        
        # Observation Request       
        f"OBR|1|{placer}||{order['exam_code']}^{esc(order['exam_text'])}^LOCAL||||||||||||||{order['accession']}"
        f"||||||{EXAMS[order['exam_code']]['modality']}",
    ]
    
    if order.get("reason"):
        segs.append(f"NTE|1||{esc(order['reason'])}")
        
    # Each segment is separated by a carriage return (\r) and the message ends with a carriage return.
    return "\r".join(segs) + "\r"



def ack_code(ack: str) -> str:
    r"""
    Extract the acknowledgment code from an HL7 ACK message.
        AA — Application Accept: MedBridge accepted the message.
        AE — Application Error: MedBridge encountered an error processing it.
        AR — Application Reject: MedBridge rejected the message.
        
    e.g.,: 
        MSH|^~\&|MEDBRIDGE|HOSPITAL|HIS|HOSPITAL|202611161000||ACK^O01|ACK001|P|2.5
        MSA|AA|HIS000001|Order accepted
        
        MSH: identifies the ACK message and its sender.
        MSA: contains the acknowledgment result.
    """
    
    for seg in ack.replace("\n", "\r").split("\r"):
        if seg.startswith("MSA|"):
            return seg.split("|")[1]
    return ""


import traceback
from datetime import datetime


def make_ack(msg: str, code: str = "AA", text: str = "") -> str:
    """Build an HL7 ACK. Segments are separated by \\r, as MLLP receivers expect."""
    segs = msg.replace("\n", "\r").split("\r")
    msh = next((s for s in segs if s.startswith("MSH")), "")
    f = msh.split("|")  # f[2]=sending app, f[3]=sending facility, f[9]=message control id

    def get(i):
        return f[i] if len(f) > i else ""

    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    ack_msh = f"MSH|^~\\&|HIS|HOSPITAL_SIM|{get(2)}|{get(3)}|{ts}||ACK|ACK{ts}|P|2.5"
    ack_msa = f"MSA|{code}|{get(9)}" + (f"|{text}" if text else "")
    return "\r".join([ack_msh, ack_msa]) + "\r"


def _field(seg: str, i: int) -> str:
    """HL7 field i of a segment (OBR-18 -> _field(obr, 18))."""
    parts = seg.split("|")
    return parts[i] if len(parts) > i else ""


def process_oru(msg: str) -> str:
    try:
        print("---- ORU received ----\n" + msg.replace("\r", "\n"))
        segs = msg.replace("\n", "\r").split("\r")

        # accession: OBR-18 in your ORM; I have not seen build_oru, so check it puts it in the same place
        obr = next((s for s in segs if s.startswith("OBR")), "")
        accession = _field(obr, 18).split("^")[0]

        # tumor volume: first OBX whose value (OBX-5) is a number
        volume = None
        for s in segs:
            if s.startswith("OBX"):
                try:
                    volume = float(_field(s, 5).split("^")[0])
                    break
                except ValueError:
                    continue

        if not accession or not set_stage(accession, "READY", volume_ml=volume):
            return make_ack(msg, "AE", f"unknown accession '{accession}'")
        return make_ack(msg, "AA")
    except Exception as e:
        traceback.print_exc()
        return make_ack(msg, "AE", str(e)[:80])