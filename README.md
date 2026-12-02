# MedBridge

Integration layer between a hospital information system (HIS), a radiology system (RIS), a PACS (Orthanc),
an AI segmentation service and a FHIR server. A new imaging order triggers an AI tumor segmentation, and the
result flows back as a DICOM-SEG, FHIR resources and an HL7 ORU message.

**Simulation only. Not a clinical system.**

```mermaid
flowchart LR
    HIS -- "HL7 ORM (NW)" --> MB[MedBridge<br/>MLLP :2575 + worker]
    MB -- "FHIR ServiceRequest" --> FHIR[(HAPI FHIR)]
    MB -- "forward ORM" --> RIS
    RIS -- "ORM (SC) status" --> MB
    RIS -- "DICOM" --> ORT[(Orthanc)]
    MB -- "poll /changes: StableStudy" --> ORT
    MB -- "study zip" --> AI[Inference service]
    AI -- "DICOM-SEG, volume" --> MB
    MB -- "SEG back into study" --> ORT
    MB -- "Observation, DiagnosticReport, Provenance" --> FHIR
    MB -- "HL7 ORU (tumor volume)" --> HIS
    ORT --- OHIF
```

## Quickstart
```bash
cp .env.example .env            # then edit the credentials
make up                         # Orthanc, HAPI FHIR, OHIF (docker compose)
make install                    # pip install -e services/integration[dev]
make fake-ai                    # placeholder AI on :8000 (or run the real service, see services/inference)
make run                        # python -m medbridge  (MLLP :2575 + background worker)
```
HIS/RIS simulators: see `services/simulators/README.md`. Every setting has a default; see `.env.example`.

## Layout
```
services/
  integration/            the MedBridge service (src layout, pip-installable)
    src/medbridge/
      hl7/                codec.py (pure functions), mllp.py (framing, client, threaded server)
      clients/            fhir.py, orthanc.py, inference.py
      persistence/        db.py (SQLite)
      orders.py           HL7 order intake (ORM NW/SC)
      workflow/           poller, reconcile, jobs, timeouts, notify, runner
      config.py, main.py
    tests/
  inference/              real nnU-Net service; fake/ is a GPU-free placeholder with the same HTTP contract
  simulators/             HIS and RIS simulators
docs/                     build guide, plan, ADRs
```

## Design decisions
- **Idempotent intake.** An order is identified by its accession number. A re-sent ORM never creates a second
  ServiceRequest or a second forward to the RIS (`orders.forwarded` flag). FHIR is written first, RIS second,
  so a failure at either step answers `AE`, the HIS re-sends, and nothing is duplicated.
- **Order-independent matching.** Whether the order or the scan arrives first, `reconcile()` re-checks pending
  studies every tick. Orders and studies that never find a partner raise an alert after `PENDING_TIMEOUT_S`.
- **Resumable jobs.** `process_job` has three steps (AI, FHIR resources, ORU). Progress is saved in `jobs.data`,
  so a retry resumes after the last finished step instead of re-running the model.
- **Failure policy.** Inference `422` is permanent and dead-letters at once. Anything else retries with
  exponential backoff (10 s, 20 s, 40 s, capped at 5 min) until `MAX_ATTEMPTS`.
- **No lost studies.** The Orthanc `/changes` cursor is persisted, so a restart continues where it stopped.
- **Best-effort notifications.** Progress pushes to the HIS never block the pipeline.
- **Transport is decoupled from logic.** `MLLPServer` takes a message handler callable.

## Tests
```bash
make test        # pytest: HL7 codec, MLLP over a real socket, order intake, matching, retry/dead-letter
make lint        # ruff
```
CI runs both on every push (`.github/workflows/ci.yml`).

## Known limitations
- A model-version bump does **not** re-queue already matched studies: `reconcile()` only reads studies with
  status `pending`. The job key includes the version, but nothing creates the second job. Tracked by the
  strict `xfail` test `test_model_version_bump_queues_a_new_job`.
- SQLite with one process-wide lock. PostgreSQL is the intended next step (`persistence/` only).
- Observation uses a local code (`TUMOR-VOL`); map it to a standard code (LOINC/SNOMED) before publishing.
