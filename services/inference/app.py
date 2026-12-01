"""HTTP layer. Contract expected by MedBridge (workflow.py / inference_client.py):
GET  /health      -> {"model": <name>, "version": <version>, ...}   (503 while the model is loading)
POST /v1/segment  -> multipart field "study" (zip of DICOM files); 422 = permanent input error
"""
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, HTTPException, UploadFile

import service
from dicom_io import InputError

_lock = threading.Lock()  # one inference at a time
_state = {"ready": False, "error": None}


@asynccontextmanager
async def lifespan(app):
    try:
        service.load_model()
        _state["ready"] = True
    except Exception as e:  # keep the process up so /health can say why
        _state["error"] = f"{e.__class__.__name__}: {e}"
        print("[inference] model failed to load:", _state["error"], flush=True)
    yield


app = FastAPI(title="MedBridge inference (nnU-Net BraTS)", lifespan=lifespan)


@app.get("/health")
def health():
    if not _state["ready"]:
        raise HTTPException(503, _state["error"] or "model is loading")
    return service.model_info()


@app.post("/v1/segment")
def segment(study: UploadFile = File(...)):
    if not _state["ready"]:
        raise HTTPException(503, _state["error"] or "model is loading")
    data = study.file.read()
    try:
        with _lock:
            return service.segment_study(data)
    except InputError as e:
        raise HTTPException(422, str(e))