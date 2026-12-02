"""MLLP transport: framing, a client call, and a threaded server.

The server knows nothing about orders: it is given an ``on_message`` callable (HL7 text in, ACK text out).
"""

import logging
import socket
import socketserver
from collections.abc import Callable

log = logging.getLogger(__name__)

SB, EB, CR = b"\x0b", b"\x1c", b"\r"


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


class _Handler(socketserver.BaseRequestHandler):
    # One handler instance per client connection, each in its own thread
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
                log.debug("received HL7 message:\n%s", msg.replace("\r", "\n"))
                self.request.sendall(SB + self.server.on_message(msg).encode("utf-8") + EB + CR)


class MLLPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address: tuple[str, int], on_message: Callable[[str], str]):
        super().__init__(address, _Handler)
        self.on_message = on_message
