# MedBridge

**Connecting a clinical AI model to the way a hospital actually works.**

[![CI](https://github.com/SarahAbuirmeileh/MedBridge/actions/workflows/ci.yml/badge.svg)](https://github.com/SarahAbuirmeileh/MedBridge/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![HL7 v2](https://img.shields.io/badge/HL7-v2%20ORM%20%2F%20ORU-informational)
![FHIR](https://img.shields.io/badge/FHIR-R4-orange)
![DICOM](https://img.shields.io/badge/DICOM-SEG-green)

---

## The problem

A tumor-segmentation model with a good Dice score is not yet a tool a hospital can use. In a hospital, nobody uploads a file to a notebook. A physician places an order in the HIS. The radiology system schedules it. The scanner pushes images to the PACS, sometimes before the order has finished arriving and sometimes hours after. Any AI result has to find the right order, be filed in the right record, and reach the people who ordered it through the interfaces those systems already speak: **HL7 v2**, **DICOM** and **FHIR**.

So the hard problem is not only to build an AI model. It is to combine the model with the existing hospital workflow: matching orders to images that arrive in any order, surviving a service that is down, never processing a study twice, and returning the result in the formats the other systems expect.

MedBridge is a working, tested reference for that integration layer. A new imaging order triggers an AI tumor segmentation, and the result flows back as a **DICOM-SEG**, **FHIR resources** and an **HL7 ORU** message, with an **OHIF** viewer on top of the same PACS.

## What it does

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

1. A doctor creates an imaging request in the **HIS simulator**. It leaves as an HL7 v2 `ORM^O01` (new order).
2. **MedBridge** validates the message, writes a FHIR `ServiceRequest` to HAPI FHIR, forwards the order to the **RIS simulator**, and returns an `ACK`.
3. The RIS acquires a scan (four MRI series: T1, T1ce, T2, FLAIR) and sends it to **Orthanc** over DICOM.
4. MedBridge sees the stable study in Orthanc and matches it to the order by **Accession Number**, whichever arrived first.
5. The study goes to the **inference service**, which returns a DICOM-SEG, a tumor volume and model information.
6. MedBridge stores the SEG back in the study, writes the FHIR result resources, and sends an `ORU` with the tumor volume to the HIS.
7. The doctor opens the study and its segmentation in **OHIF**.

## Components

| Component | Role | Where |
|---|---|---|
| MedBridge integration service | MLLP listener, order intake, matching, job runner, FHIR and HL7 output | `services/integration/` |
| Inference service | nnU-Net tumor segmentation behind an HTTP contract (plus a GPU-free threshold placeholder) | `services/inference/` |
| HIS and RIS simulators | Stand-ins for the hospital order system and the radiology/scanner side | `services/simulators/` |
| Orthanc | PACS, DICOMweb and the OHIF plugin | Docker |
| HAPI FHIR + PostgreSQL | FHIR R4 server and its database | Docker |
| NIFTI-to-DICOM | Converts BraTS NIfTI volumes to DICOM series for the scan library | `NIFTI-to-DICOM/` |

## Quickstart

### Prerequisites

- Git, Docker with Compose v2, and Python 3.11 or later
- `make` (Linux and macOS). On Windows use WSL, or run the plain commands shown next to each `make` target.
- A GPU is **not** required. The tumor model runs hosted (default) or you can use the threshold placeholder locally.

### 1. Clone and configure

```bash
git clone https://github.com/SarahAbuirmeileh/MedBridge.git
cd MedBridge
cp env_example.txt .env # fill the environment variables
```

Open `.env` and set the three secrets (`ORTHANC_PASSWORD`, `POSTGRES_PASSWORD`, and `ORTHANC_USERNAME` if you want a different user). Everything else has a working local default. Docker Compose reads `.env` from the repository root automatically, so keep it there. The full variable reference is [below](#configuration-reference).

### 2. Start the infrastructure

```bash
make up              # docker compose up -d   (Orthanc, HAPI FHIR, PostgreSQL)
```

Check that it is healthy:

| Service | URL |
|---|---|
| Orthanc Explorer | http://localhost:8042 (log in with `ORTHANC_USERNAME` / `ORTHANC_PASSWORD`) |
| OHIF viewer | http://localhost:8042/ohif/ |
| HAPI FHIR | http://localhost:8081/fhir/metadata |

HAPI FHIR can take a minute to come up on the first start.

### 3. Install the integration service

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
make install         # pip install -e "services/integration[dev]"
```

### 4. Choose an inference backend

The integration service only needs `INFERENCE_URL` to point at something that implements the [inference contract](#the-http-contract). Pick one:

| Option | Set `INFERENCE_URL` to | Notes |
|---|---|---|
| **Hosted nnU-Net (default)** | `https://sarahabuirmeileh--medbridge-inference-web.us-east.modal.run` | Real model, no GPU or download on your side. The first call after idle time can be slow while the container starts. |
| **Threshold placeholder** | `http://localhost:8000` | Run `make fake-ai`. Intensity threshold plus largest connected component, no GPU, same HTTP contract. |
| **Your own container** | `http://localhost:8000` (or your host) | See [Run the model locally with Docker](#run-the-model-locally-with-docker). |

For the placeholder, in a second terminal:

```bash
make fake-ai         # cd services/inference/fake && uvicorn app:app --port 8000
```

### 5. Run MedBridge

```bash
make run             # python -m medbridge   (MLLP :2575 + background worker)
```

### 6. Start the simulators

<<VERIFY: paste the exact start commands from services/simulators/README.md. I could not read that file. Expected shape: one command for the HIS (web UI on http://localhost:8001, ORU receiver on :2577) and one for the RIS (MLLP on :2576), each run from its own terminal with the venv active.>>

### 7. Run one case end to end

1. Open the HIS at http://localhost:8001 and select or create a patient.
2. Request a **Brain MRI** exam. The request is sent to MedBridge as an HL7 `ORM`.
3. In the RIS, find the pending exam, choose a case from `scan_library/`, and acquire it. The four series are sent to Orthanc as one study.
4. Watch the request status in the HIS move through the pipeline. When it finishes, the HIS receives the `ORU` with the tumor volume.
5. Open the study from the HIS link, or go to http://localhost:8042/ohif/, to view the image and the segmentation.
6. Inspect the FHIR side: `http://localhost:8081/fhir/ServiceRequest`, `.../Observation`, `.../DiagnosticReport`.

### Stop everything

```bash
make down            # docker compose down   (add -v to also delete Orthanc and FHIR data)
```

### Troubleshooting

| Symptom | Likely cause |
|---|---|
| `docker compose` warns that variables are not set | `.env` is missing or not in the repository root. |
| Orthanc returns 401 | Use the credentials from `.env`. Authentication is enabled in `docker-compose.yml`. |
| Port already in use | Change the matching `*_PORT` in `.env` and restart. |
| Orders are accepted but nothing is processed | MedBridge cannot reach `INFERENCE_URL`, Orthanc or HAPI. Check `/health` on the inference service and the MedBridge log. |
| Jobs stay in retry | Inference timeouts are governed by `INFERENCE_TIMEOUT_S` and attempts by `MAX_ATTEMPTS`. |

## The AI model

### Task and data

Brain tumor segmentation on multi-parametric MRI. The model was trained on **BraTS 2020** (369 training cases, four modalities: T1, T1ce, T2, FLAIR), obtained through Kaggle (`awsaf49/brats2020-training-data`) and converted to the nnU-Net dataset format as `Dataset137`. 

### Method

[nnU-Net v2](https://github.com/MIC-DKFZ/nnUNet) (Isensee et al., *Nature Methods*, 2021), a self-configuring framework for biomedical segmentation. It picks the preprocessing, patch size and architecture from the dataset fingerprint, which makes the result reproducible and avoids hand-tuned architecture claims.

| Item | Value |
|---|---|
| Configuration | `3d_fullres`, fold 0 |
| Trainer | `nnUNetTrainer_100epochs` |
| Split | 295 training / 74 validation cases (fold 0) |
| Training hardware | Google Colab T4 (about 8 minutes per epoch), resumed on Kaggle from epoch 38 |
| Epochs | 100, completed |
| Final mean validation Dice | **0.8698** (fold 0 internal validation) |

How to read that number: it comes from the fold 0 validation split of the training set. It is not a held-out test set, it is a single fold, and no external validation has been done. Treat it as evidence that the pipeline trains correctly, not as a clinical performance claim.

### The HTTP contract

Any implementation can sit behind `INFERENCE_URL` as long as it follows this interface. That is how the real model and the placeholder are interchangeable.

| Endpoint | Behavior |
|---|---|
| `GET /health` | Liveness check. MedBridge calls it with a 5 second timeout. |
| `POST /v1/segment` | Multipart upload, field name `study`, a zip of the DICOM study. Returns the DICOM-SEG, the tumor volume and model information. MedBridge waits up to `INFERENCE_TIMEOUT_S` (default 600 s). |

Error handling on the MedBridge side: HTTP `422` is a permanent failure (bad input) and goes straight to the dead-letter state. Any other failure is retried with backoff.


### Use the hosted model

The nnU-Net service is deployed on [Modal](https://modal.com/docs):

```
https://sarahabuirmeileh--medbridge-inference-web.us-east.modal.run
```

```bash
curl https://sarahabuirmeileh--medbridge-inference-web.us-east.modal.run/health
```

Set it as `INFERENCE_URL` and MedBridge will use it. **Send only synthetic or public research data to this endpoint.** Do not send real patient images to it.

### Use the simple threshold model

If you do not want to depend on the hosted service, or you have no network, use the placeholder. It applies an intensity threshold and keeps the largest connected component, then writes a DICOM-SEG with `highdicom`. It is fast and needs no GPU, and it exists to prove the integration works independently of any deep-learning model.

```bash
make fake-ai                       # serves on http://localhost:8000
# in .env
INFERENCE_URL=http://localhost:8000
```

### Run the model locally with Docker


```bash
docker build -t medbridge-inference services/inference
docker run --rm --gpus all -p 8000:8000 medbridge-inference
curl http://localhost:8000/health
```

Then set `INFERENCE_URL=http://localhost:8000` in `.env`. Without a GPU, nnU-Net 3D inference on CPU works but is slow; the threshold service is the practical choice there. Running with `--gpus` requires the NVIDIA Container Toolkit on the host.

### Deploy it yourself on Modal

1. Create a Modal account and install the client: `pip install modal`, then `modal setup`.
2. From the repository root, deploy the inference app:

   ```bash
   modal deploy
   ```

3. Modal prints a URL of the form `https://<workspace>--<app>-<function>.modal.run`. For this project the app is `medbridge-inference` and the web function is `web`.
4. Put that URL in `INFERENCE_URL` and check `/health`.

Modal scales to zero when idle, so the first request after a quiet period includes a container cold start. Raise `INFERENCE_TIMEOUT_S` if that first call times out.

## Configuration reference

All settings live in `.env`. Start from `env_example.txt`. Variables marked "secret" must be set by you.

| Group | Variable | Meaning |
|---|---|---|
| General | `HOST` | Default bind address for local services. |
| Orthanc | `ORTHANC_USERNAME`, `ORTHANC_PASSWORD` | Orthanc login (secret). Compose also uses them to configure authentication. |
| | `ORTHANC_URL`, `ORTHANC_REST` | Orthanc REST base URL (`http://localhost:8042`). |
| | `ORTHANC_HOST`, `ORTHANC_PORT` | Orthanc HTTP host and port. |
| | `ORTHANC_DICOM_PORT`, `ORTHANC_AET` | DICOM listener port (4242) and Application Entity Title. |
| HAPI FHIR | `HAPI_FHIR_PORT` (also `HAPI_PORT`) | Host port mapped to the HAPI container. |
| | `FHIR_BASE` | FHIR base URL (`http://localhost:8081/fhir`). |
| PostgreSQL | `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | HAPI database (password is a secret). |
| | `POSTGRES_HOST`, `POSTGRES_PORT` | Used inside the Compose network (`hapi-db:5432`). |
| MedBridge | `MEDBRIDGE_HOST`, `MEDBRIDGE_PORT` (also `MLLP_PORT`) | MLLP listener, default 2575. |
| | `MEDBRIDGE_DB` | SQLite file for workflow state. |
| | `INFERENCE_URL` | Inference backend. See [Choose an inference backend](#4-choose-an-inference-backend). |
| | `INFERENCE_TIMEOUT_S` | Max wait for one inference call (default 600). |
| HIS | `HIS_DB`, `HIS_URL` | HIS simulator database and base URL (`http://localhost:8001`). |
| RIS | `RIS_HOST`, `RIS_PORT` (also `RIS_MLLP_PORT`) | RIS MLLP endpoint, default 2576. |
| | `RIS_DB`, `RIS_AET` | RIS database and AE title. |
| | `SCAN_LIBRARY` | Folder of DICOM cases the RIS can acquire. |
| | `NOTIFY_MEDBRIDGE` | `1` makes the RIS send status updates (ORM SC) to MedBridge. |
| | `SEND_MODE` | How the RIS sends images (`dicom`). |
| ORU | `ORU_HOST`, `ORU_PORT` | Where the HIS receives result messages (2577). |
| Processing | `POLL_SECONDS` | Orthanc polling interval. |
| | `MAX_ATTEMPTS` | Retries before a job is dead-lettered. |
| | `PENDING_TIMEOUT_S` | How long an unmatched order or study waits before an alert. |
| | `STRICT_PATIENT_CHECK` | `1` rejects a study whose patient does not match the order. |
| | `PATIENT_ID_SYSTEM` | Identifier system used for patient IDs in FHIR. |
| Viewer | `OHIF_VIEWER_URL` | Link target for "open in viewer". |

Some variables appear twice under different names (`HAPI_PORT` and `HAPI_FHIR_PORT`, `MEDBRIDGE_PORT` and `MLLP_PORT`, `RIS_PORT` and `RIS_MLLP_PORT`, `ORTHANC_URL` and `ORTHANC_REST`). Set both to the same value.

## Design decisions

- **Idempotent intake.** An order is identified by its accession number. A re-sent ORM never creates a second `ServiceRequest` or a second forward to the RIS (`orders.forwarded` flag). FHIR is written first and the RIS second, so a failure at either step answers `AE`, the HIS re-sends, and nothing is duplicated.
- **Order-independent matching.** Whether the order or the scan arrives first, `reconcile()` re-checks pending studies every tick. Orders and studies that never find a partner raise an alert after `PENDING_TIMEOUT_S`.
- **Resumable jobs.** `process_job` has three steps: AI, FHIR resources, ORU. Progress is saved in `jobs.data`, so a retry resumes after the last finished step instead of re-running the model.
- **Failure policy.** Inference `422` is permanent and dead-letters at once. Anything else retries with exponential backoff (10 s, 20 s, 40 s, capped at 5 minutes) until `MAX_ATTEMPTS`.
- **No lost studies.** The Orthanc `/changes` cursor is persisted, so a restart continues where it stopped.
- **Best-effort notifications.** Progress pushes to the HIS never block the pipeline.
- **Transport is decoupled from logic.** `MLLPServer` takes a message handler callable, so the HL7 logic is tested without sockets and the framing is tested with real ones.
- **Swappable AI.** The integration service depends only on the inference contract, so the threshold placeholder and the nnU-Net service are interchangeable without code changes.

### What happens when something fails

| Situation | Behavior |
|---|---|
| Invalid HL7 message | Error acknowledgment, no FHIR resource created. |
| Same order sent twice | Recognized by accession number, no second `ServiceRequest`, no second RIS forward. |
| Scan arrives before its order | Stays pending, matched when the order arrives, alert after `PENDING_TIMEOUT_S`. |
| Order arrives, no scan follows | Stays pending, alert after `PENDING_TIMEOUT_S`. |
| FHIR server or Orthanc unavailable | Retry with exponential backoff, dead-letter after `MAX_ATTEMPTS`. |
| Inference service down or timing out | Retry with backoff, then dead-letter. |
| Inference rejects the input (HTTP 422) | Dead-lettered immediately, no retry. |
| Service restarts mid-job | Job resumes after its last completed step. |

## Repository layout

```
services/
  integration/            MedBridge service (src layout, pip-installable)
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
NIFTI-to-DICOM/           BraTS NIfTI to DICOM conversion
ohif/                     OHIF configuration
docs/                     build guide, plan, ADRs
```

## Tests

```bash
make test        # cd services/integration && python -m pytest -q
make lint        # ruff check + ruff format --check
```

CI (`.github/workflows/ci.yml`) runs both on every push.

| Area | What the tests check |
|---|---|
| HL7 codec | Parsing and building ORM, ACK and ORU messages as pure functions, including malformed input. |
| MLLP | Message framing and the client/server round trip over a real socket. |
| Order intake | New orders, status updates, duplicates, and the `AE` path when a downstream write fails. |
| Matching | Order-first, scan-first, and timeout behavior of `reconcile()`. |
| Retry and dead-letter | Backoff schedule, permanent versus transient errors, and resuming a job after a finished step. |
=


Useful variations:

```bash
cd services/integration
python -m pytest -v                          # one line per test
python -m pytest -k "reconcile" -v           # tests whose name matches
python -m pytest -x                          # stop at the first failure
python -m pytest -rx                         # show the xfail reason
```

## Standards implemented

| Standard | Used for |
|---|---|
| HL7 v2 over MLLP | `ORM^O01` orders (NW new, SC status change), `ACK`, `ORU` results |
| FHIR R4 | `ServiceRequest`, `Observation`, `DiagnosticReport`, `Provenance` on HAPI FHIR |
| DICOM / DICOMweb | Study storage in Orthanc, DICOM-SEG output, OHIF access |

## Limitations

- The model was validated on one cross-validation fold of one public dataset. No external or clinical validation.


## References

- Isensee F. et al. nnU-Net: a self-configuring method for deep learning-based biomedical image segmentation. *Nature Methods* 18, 2021. Code: https://github.com/MIC-DKFZ/nnUNet
- Menze B. et al. The Multimodal Brain Tumor Image Segmentation Benchmark (BRATS). *IEEE Transactions on Medical Imaging*, 2015.
- Bakas S. et al. Identifying the Best Machine Learning Algorithms for Brain Tumor Segmentation, Progression Assessment, and Overall Survival Prediction in the BRATS Challenge. arXiv:1811.02629.
- HL7 FHIR R4: https://hl7.org/fhir/R4/
- HAPI FHIR: https://hapifhir.io/
- Orthanc Book: https://orthanc.uclouvain.be/book/
- OHIF Viewer: https://ohif.org/
- DICOM Standard: https://www.dicomstandard.org/
- highdicom: https://github.com/ImagingDataCommons/highdicom
- Modal documentation: https://modal.com/docs

## Author

**Sarah Abu Irmeileh**, Medical Computing Researcher and Engineer.
GitHub: [@SarahAbuirmeileh](https://github.com/SarahAbuirmeileh)
