# MedBridge MVP: integration service + placeholder AI

Simulation only. Not a clinical system.

## Run (3 terminals)
    # 1. AI service (placeholder threshold model)
    cd services/inference && pip install -r requirements.txt && uvicorn app:app --port 8000
    # 2. Integration service (MLLP :2575 + background worker)
    cd services/integration && pip install -r requirements.txt && python main.py
    # 3. Your HIS/RIS simulators, Orthanc (:8042), HAPI FHIR (:8080)

Env vars (defaults in config.py): RIS_HOST/RIS_PORT (2576), ORU_HOST/ORU_PORT (2577),
FHIR_BASE, ORTHANC_URL, INFERENCE_URL, PATIENT_ID_SYSTEM, STRICT_PATIENT_CHECK.

## Replacing the placeholder
Edit `predict_mask()` in services/inference/threshold_model.py and change MODEL_VERSION.
The job key contains model name and version, so a new version reprocesses studies once.
