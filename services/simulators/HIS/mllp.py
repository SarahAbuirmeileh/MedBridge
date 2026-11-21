import socket
import socketserver
from config import MEDBRIDGE_HOST, MEDBRIDGE_PORT
from hl7_v2 import process_oru

# -------------------------------------------------
# MLLP

SB, EB, CR = b"\x0b", b"\x1c", b"\r"

def send_mllp(message: str, timeout: float = 5.0) -> str:
    """Send one HL7 message framed with MLLP"""
    print(f"Sending to MedBridge ({MEDBRIDGE_HOST}:{MEDBRIDGE_PORT})\n{message.replace(chr(13), chr(10))}")
    with socket.create_connection(
        (MEDBRIDGE_HOST, MEDBRIDGE_PORT), 
        timeout=timeout) as client:
        
        client.sendall(SB + message.encode("utf-8") + EB + CR)
        
        # To guarantee that we receive the entire response
        # TCP is a stream-oriented protocol, meaning that data can be received in chunks of bytes
        
        response = b"" # b -> bytes
        while not response.endswith(EB + CR):
            # 4096 the maximum amount of data to be received at once (buffer size)
            chunk = client.recv(4096)
            if not chunk:
                break
            response += chunk

    # strip() ->  HL7 message framing characters
    # decode() -> convert bytes to string using utf-8 encoding, and replace any invalid characters with a replacement character
    return response.strip(SB + EB + CR).decode("utf-8", "replace")


# -------------------------------------------------
# MLLP listener (receives ORU^R01 from MedBridge when the tumor seg is done)

class OruHandler(socketserver.BaseRequestHandler):
    # Handle each connection and process incoming ORU messages
    def handle(self):
        # Outer loop: receive all TCP data
        # The inner one: process all complete HL7 msg
        
        # We cannot guarantee that the whole msg is received at once
        buf = b""

        while True:
            chunk = self.request.recv(4096)

            if not chunk:
                # No bytes -> the connection has closed
                return

            buf += chunk

            while EB + CR in buf:
                # We might have more than one complete msg in the buffer
                
                # frame = SB + MSG (everything before EB+CR)
                frame, buf = buf.split(EB + CR, 1)

                # The ACK that goes back to MedBridge
                reply = process_oru(
                    frame.lstrip(SB).decode("utf-8", "replace")
                )

                self.request.sendall(
                    SB + reply.encode("utf-8") + EB + CR
                )


class MllpServer(socketserver.ThreadingTCPServer):
    # Listen for incoming TCP connections
    allow_reuse_address = True
    daemon_threads = True