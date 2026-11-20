"""
MedBridge integration service

Listener for HL7 from HIS
Listen for ORU from Orthanc

  HIS --ORM^O01 NW--> [MLLP :2575] --> FHIR ServiceRequest, forward to RIS, ACK relayed
  RIS --ORM^O01 SC--> [MLLP :2575] --> exam status stored
  Orthanc StableStudy --> match by accession --> ImagingStudy --> AI --> SEG back to Orthanc
                      --> Observation + DiagnosticReport + Provenance --> ORU^R01 to the hospital system
"""
import socketserver
import threading

import config
import db
import workflow
from hl7_utils import CR, EB, SB
from orders import handle_message


class Handler(socketserver.BaseRequestHandler):
    # This creates a TCP server that can handle multiple clients using separate threads 
    # Whenever a client establishes a connection, the server creates a handler instance for that connection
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
                
                self.request.sendall(
                    SB + handle_message(msg).encode("utf-8") + EB + CR
                    )


if __name__ == "__main__":
    db.init()
    threading.Thread(
        target=workflow.loop, 
        daemon=True
    ).start()
    
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    socketserver.ThreadingTCPServer.daemon_threads = True
    
    # listener for incoming connections from HIS & RIS
    with socketserver.ThreadingTCPServer(("0.0.0.0", config.MLLP_PORT), Handler) as srv:
        print(f"MedBridge on MLLP {config.MLLP_PORT}; RIS {config.RIS_HOST}:{config.RIS_PORT}; "
              f"ORU to {config.ORU_HOST}:{config.ORU_PORT}")
        
        srv.serve_forever()




