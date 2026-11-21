"""
Inference service. Run: uvicorn app:app --port 8000

POST /v1/segment   multipart field "study": a zip of the DICOM instances of one study
                   -> JSON (volume, model info, DICOM-SEG as base64)
GET  /health
"""
from fastapi import FastAPI, File, HTTPException, UploadFile
import uvicorn
import threshold_model as model
from config import HOST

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


if __name__ == "__main__":
    uvicorn.run(
        "app:app", 
        host=HOST,
        port=8000,
        reload=True
    )
