"""
MedBridge: integration service + inference service in one process.
Run: python app.py

MLLP :config.MLLP_PORT   HL7 listener for HIS/RIS (ORM/ORU), plus workflow loop
HTTP :8000               POST /v1/segment (zip of one study's DICOM instances), GET /health
"""
import asyncio
import socketserver
import threading
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, File, HTTPException, UploadFile

import config
import db
import threshold_model as model
import workflow
from hl7_utils import CR, EB, SB
from orders import handle_message


# ---------------- MLLP listener ----------------

class Handler(socketserver.BaseRequestHandler):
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
                print("---- received ----\n" + msg.replace("\r", "\n"))
                self.request.sendall(SB + handle_message(msg).encode("utf-8") + EB + CR)


class MLLPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def start_mllp() -> MLLPServer:
    db.init()
    threading.Thread(target=workflow.loop, daemon=True).start()

    srv = MLLPServer(("0.0.0.0", config.MLLP_PORT), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"MedBridge on MLLP {config.MLLP_PORT}; RIS {config.RIS_HOST}:{config.RIS_PORT}; "
          f"ORU to {config.ORU_HOST}:{config.ORU_PORT}")
    return srv


# ---------------- FastAPI inference service ----------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    srv = start_mllp()
    try:
        yield
    finally:
        await asyncio.to_thread(srv.shutdown)   # must run off the serve_forever thread
        srv.server_close()


app = FastAPI(title="MedBridge inference (placeholder)", lifespan=lifespan)


@app.get("/health")
def health():
    return {"status": "ok", "model": model.MODEL_NAME, "version": model.MODEL_VERSION}


@app.post("/v1/segment")
def segment(study: UploadFile = File(...)):
    try:
        return model.segment_study(study.file.read())
    except ValueError as e:                      # bad input: retrying will not help
        raise HTTPException(status_code=422, detail=str(e))


if __name__ == "__main__":
    # Pass the app object, not "app:app". A string target makes uvicorn re-import
    # app.py as a second module, which is what would start everything twice.
    uvicorn.run(app, host=config.HOST, port=8000)