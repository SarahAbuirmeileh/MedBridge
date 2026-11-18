import socket
import socketserver

from hl7_utils import process_orm

# ---------- MLLP framing ----------

SB, EB, CR = b"\x0b", b"\x1c", b"\r"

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
