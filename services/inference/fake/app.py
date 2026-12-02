"""Placeholder inference service (threshold model), for running MedBridge without the real nnU-Net.

Run: cd services/inference/fake && uvicorn app:app --port 8000
Same HTTP contract as services/inference: GET /health, POST /v1/segment (zip of one study's DICOM instances).
Handy as a test double for CI: no GPU, no torch.
"""
from fastapi import FastAPI, File, HTTPException, UploadFile

import threshold_model as model

app = FastAPI(title="MedBridge inference (placeholder)")


@app.get("/health")
def health():
    return {"status": "ok", "model": model.MODEL_NAME, "version": model.MODEL_VERSION}


@app.post("/v1/segment")
def segment(study: UploadFile = File(...)):
    try:
        return model.segment_study(study.file.read())
    except ValueError as e:                      # bad input: retrying will not help
        raise HTTPException(status_code=422, detail=str(e))
