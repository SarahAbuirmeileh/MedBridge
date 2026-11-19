import re
import socket
from datetime import datetime, timezone

SB, EB, CR = b"\x0b", b"\x1c", b"\r"


def now_ts() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")


def control_id(msg: str) -> str:
    # Extract msg ID control from MSH-10
    msh = msg.split("\r")[0].split("|")
    return msh[9] if len(msh) > 9 else ""


def segments(msg: str) -> dict:
    """First occurrence of each segment, split into fields (index = HL7 field number, except MSH)."""
    out = {}
    for line in msg.replace("\n", "\r").split("\r"):
        if len(line) >= 3 and line[:3] not in out:
            out[line[:3]] = line.split("|")
    return out


def f(parts, i):
    """ Access a field component without indexing errors""" 
    return parts[i] if parts and len(parts) > i else ""


def comp(field: str, i: int = 1) -> str:
    """i-th component (1-based) of the first repetition of a field."""
    reps = field.split("~")[0].split("^")
    return reps[i - 1] if len(reps) >= i else ""


def esc(text: str) -> str:
    """Free text from HL7 delimiters"""
    return re.sub(r"[|^~\\&\r\n]", " ", str(text))


def make_ack(msg: str, code: str, text: str = "") -> str:
    msh = msg.split("\r")[0].split("|")
    sender_app, sender_fac = f(msh, 2), f(msh, 3)   # reply to whoever sent it
    ts = now_ts()
    ack = (f"MSH|^~\\&|MEDBRIDGE|MEDBRIDGE|{sender_app}|{sender_fac}|{ts}||ACK|MB{ts}|P|2.5"
           f"\rMSA|{code}|{control_id(msg)}")
    text = esc(text)
    return ack + (f"|{text}" if text else "") + "\r"


def send_mllp(message: str, host: str, port: int, timeout: float = 5.0) -> str:
    with socket.create_connection((host, port), timeout=timeout) as s:
        s.sendall(SB + message.encode("utf-8") + EB + CR)
        buf = b""
        while not buf.endswith(EB + CR):
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk
    return buf.strip(SB + EB + CR).decode("utf-8", "replace")


def ack_result(reply: str):
    """(code, text) from an ACK, or ('AE', reason) if there is no MSA."""
    msa = segments(reply).get("MSA")
    if not msa:
        return "AE", "no MSA in reply"
    return f(msa, 1), f(msa, 3)


def build_oru(order: dict, volume_ml: float, model: dict, control: str) -> str:
    """ORU^R01 with the tumor volume as a numeric OBX (preliminary) plus a text OBX naming the model."""
    ts = now_ts()
    msh = (f"MSH|^~\\&|MEDBRIDGE|MEDBRIDGE|{order['sender_app']}|{order['sender_fac']}|{ts}||"
           f"ORU^R01^ORU_R01|{control}|P|2.5")
    orc = f"ORC|RE|{esc(order['placer'])}|{esc(order['filler'])}"
    obr = ["OBR"] + [""] * 25
    obr[1], obr[2], obr[3] = "1", esc(order["placer"]), esc(order["filler"])
    obr[4] = f"{esc(order['service_code'])}^{esc(order['service_text'])}"
    obr[7], obr[18], obr[22], obr[24], obr[25] = ts, esc(order["accession"]), ts, "RAD", "P"
    obx1 = f"OBX|1|NM|TUMOR-VOL^Tumor volume (AI)^MEDBRIDGE||{volume_ml:.3f}|mL^milliliter^UCUM|||||P"
    obx2 = (f"OBX|2|TX|AI-MODEL^AI model^MEDBRIDGE||{esc(model['name'])} {esc(model['version'])} "
            f"({esc(model.get('kind', ''))}), preliminary, not for clinical use|||||||P")
    return "\r".join([msh, order["pid_raw"], orc, "|".join(obr), obx1, obx2]) + "\r"
