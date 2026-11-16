"""
Temporary stand-in for the MedBridge listener: prints every HL7 message and returns ACK (AA).
Run: python mllp_stub.py [port]      (default 2575)
Delete once the real MedBridge MLLP listener exists.
"""
import socketserver
import sys
from datetime import datetime, timezone

SB, EB, CR = b"\x0b", b"\x1c", b"\r"


def control_id(msg: str) -> str:
    msh = msg.split("\r")[0].split("|")
    return msh[9] if len(msh) > 9 else ""


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        buf = b""
        while not buf.endswith(EB + CR):
            chunk = self.request.recv(4096)
            if not chunk:
                return
            buf += chunk
        msg = buf.strip(SB + EB + CR).decode("utf-8", "replace")
        print("---- received ----\n" + msg.replace("\r", "\n"))
        ts = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        ack = f"MSH|^~\\&|MEDBRIDGE|MEDBRIDGE|HIS|HOSPITAL_SIM|{ts}||ACK|STUB{ts}|P|2.5\rMSA|AA|{control_id(msg)}\r"
        self.request.sendall(SB + ack.encode() + EB + CR)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 2575
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    with socketserver.ThreadingTCPServer(("0.0.0.0", port), Handler) as srv:
        print(f"MLLP stub listening on {port}")
        srv.serve_forever()
