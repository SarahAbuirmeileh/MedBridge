"""
Minimal MLLP receiver for testing the result path. Prints every message and answers AA.
Run: python oru_receiver.py [port]     (default 2577, the ORU_PORT MedBridge sends to)
Use it only until your HIS/RIS simulator can receive ORU^R01 itself.
"""
import socketserver
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services" / "integration"))
from hl7_utils import CR, EB, SB, make_ack  # noqa: E402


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
                print("---- ORU received ----\n" + msg.replace("\r", "\n"))
                self.request.sendall(SB + make_ack(msg, "AA").encode() + EB + CR)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 2577
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    with socketserver.ThreadingTCPServer(("0.0.0.0", port), Handler) as srv:
        print(f"ORU receiver on {port}")
        srv.serve_forever()
