"""
Temporary MedBridge MLLP listener (MVP). Replace piece by piece with the real integration service.

  HIS --ORM^O01 (ORC-1=NW)--> [here] --forward--> RIS ; the RIS's ACK is relayed back to the HIS
  RIS --ORM^O01 (ORC-1=SC)--> [here]  exam status update: ACK + print (matching with Orthanc comes later)

Run: python mllp_stub.py [port]      (default 2575)
Env: RIS_HOST (default 127.0.0.1), RIS_PORT (default 2576)
"""
import os
import re
import socket
import socketserver
import sys
from datetime import datetime, timezone

SB, EB, CR = b"\x0b", b"\x1c", b"\r"
RIS_HOST = os.getenv("RIS_HOST", "127.0.0.1")
RIS_PORT = int(os.getenv("RIS_PORT", "2576"))


def control_id(msg: str) -> str:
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
    return parts[i] if parts and len(parts) > i else ""


def make_ack(msg: str, code: str, text: str = "") -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    msh = msg.split("\r")[0].split("|")
    sender_app, sender_fac = f(msh, 2), f(msh, 3)   # reply to whoever sent it
    text = re.sub(r"[|^~\\&\r\n]", " ", text)
    ack = f"MSH|^~\\&|MEDBRIDGE|MEDBRIDGE|{sender_app}|{sender_fac}|{ts}||ACK|STUB{ts}|P|2.5\rMSA|{code}|{control_id(msg)}"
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


def forward_to_ris(msg: str):
    """Returns (ack_code, text) from the RIS. Unreachable RIS -> AE so the HIS can send again later."""
    try:
        reply = send_mllp(msg, RIS_HOST, RIS_PORT)
    except OSError as e:
        return "AE", f"RIS unreachable ({e.__class__.__name__})"
    msa = segments(reply).get("MSA")
    if not msa:
        return "AE", "RIS sent no MSA"
    return f(msa, 1), f(msa, 3)


def handle_message(msg: str) -> str:
    seg = segments(msg)
    msh, pid, orc, obr = seg.get("MSH"), seg.get("PID"), seg.get("ORC"), seg.get("OBR")
    if not msh or f(msh, 8).split("^")[0] != "ORM":
        return make_ack(msg, "AR", f"Unsupported message type {f(msh, 8)}")
    if not (pid and orc and obr):
        return make_ack(msg, "AE", "ORM needs PID, ORC and OBR")
    accession = f(obr, 18)
    if not accession:
        return make_ack(msg, "AE", "Accession Number missing (OBR-18)")

    control = f(orc, 1)
    if control == "NW":                       # new order from the HIS -> RIS
        code, text = forward_to_ris(msg)
        print(f"[NW] {accession} -> RIS: {code} {text}")
        return make_ack(msg, code, text)
    if control == "SC":                       # status change from the RIS
        print(f"[SC] {accession} status {f(orc, 5)} (not matched to Orthanc yet)")
        return make_ack(msg, "AA")
    return make_ack(msg, "AR", f"Order control {control} not supported")


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        buf = b""
        while True:
            chunk = self.request.recv(4096)
            if not chunk:
                return
            buf += chunk
            while EB + CR in buf:
                frame, buf = buf.split(EB + CR, 1)
                msg = frame.lstrip(SB).decode("utf-8", "replace")
                print("---- received ----\n" + msg.replace("\r", "\n"))
                self.request.sendall(SB + handle_message(msg).encode("utf-8") + EB + CR)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 2575
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    socketserver.ThreadingTCPServer.daemon_threads = True
    with socketserver.ThreadingTCPServer(("0.0.0.0", port), Handler) as srv:
        print(f"MedBridge listener on {port} (forwarding orders to RIS {RIS_HOST}:{RIS_PORT})")
        srv.serve_forever()