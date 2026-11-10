# Simulated Hospital Integration Layer: AI Segmentation with DICOM, HL7 v2 and FHIR

> Working title: **MedBridge** (rename freely)
> Status of facts: tool names, image names, versions and URLs below come from my own knowledge and were **not verified live**. Verify each against current docs before depending on it. Items marked **[VERIFY]** are the ones I am least sure about.

---

## 1. Goal

Build a containerized, end-to-end integration system that behaves like a small hospital environment around your brain tumor segmentation model:

1. An **order** arrives (HL7 v2 and/or FHIR).
2. An **imaging study** arrives (DICOM).
3. The system **matches** order and study, runs **AI inference**, and produces a **DICOM-SEG** plus a **tumor volume**.
4. Results flow **back** as **FHIR resources** and an **HL7 v2 ORU** message, with provenance, audit logging, retries and error handling.
5. The result is viewable in a standard viewer.

**Why this project:** target roles ask for "production healthcare data exchange using FHIR, HL7 v2, or related interoperability standards". This project gives you demonstrable, honest evidence of that skill, and the same layer is a plausible core of a local startup product.

**Honest framing (important):** this is a *simulated* environment. On your CV write "implemented ... in a simulated hospital environment", not "production".

---

## 2. Key design decision: model-agnostic from day one

Do **not** wait for the deep learning model. Build the integration around an inference service with a fixed contract (input: DICOM study, output: DICOM-SEG + JSON with volume and model metadata).

- **Phase A:** a **stub model** (for example a simple intensity threshold) so the whole pipeline works end to end.
- **Phase B:** swap in the real nnU-Net / MONAI model with no change to the integration code.

This lets you start today and run the DL project in parallel.

---

## 3. Architecture

```
 Synthea (synthetic patients, FHIR)
        |
        v
 +--------------+     HL7 v2 ORM (MLLP)      +--------------------+
 | Mock RIS/HIS | -------------------------> |                    |
 | (simulator)  | <------------------------- |  Integration       |
 +--------------+     HL7 v2 ORU + ACK       |  Service (Python)  |
                                             |  - MLLP listener   |
 +--------------+   DICOM C-STORE            |  - order matching  |
 | Modality     | --> Orthanc (PACS) ------> |  - orchestration   |
 | simulator    |     study-stable event     |  - result publish  |
 +--------------+                            |  - retry/DLQ       |
                                             +---------+----------+
                                                       |
                         +-----------------------------+---------------+
                         v                             v               v
                 Inference service             HAPI FHIR server    Keycloak (OAuth2)
                 (stub, then nnU-Net)          Patient, ServiceRequest,
                 -> DICOM-SEG + volume         ImagingStudy, Observation,
                                               DiagnosticReport, Provenance,
                                               Device, AuditEvent
                                                       |
                                                       v
                                               OHIF viewer (via Orthanc DICOMweb)
```

**Order-to-study matching:** use the DICOM **Accession Number** (tag 0008,0050) as the join key between the order and the study. This mirrors real radiology workflow and is a detail interviewers like.

---

## 4. Tech stack (proposed)

| Concern | Choice | Notes |
|---|---|---|
| Integration service | Python 3.11+, FastAPI | Your strongest language |
| HL7 v2 parsing | `python-hl7` or `hl7apy` | **[VERIFY]** maintenance status and API |
| FHIR models | `fhir.resources` | **[VERIFY]** supported FHIR version |
| FHIR server | HAPI FHIR JPA server (Docker) | Pin an exact version |
| PACS | Orthanc (Docker) with DICOMweb plugin | **[VERIFY]** the official Docker image name and plugin options |
| Viewer | OHIF | Connect through Orthanc DICOMweb |
| DICOM libs | `pydicom`, `pynetdicom` | Check current docs for the SEG writing approach (`highdicom` is one option **[VERIFY]**) |
| Auth | Keycloak (OAuth2) | Keep it simple: client credentials for service-to-service |
| State / retries | PostgreSQL + a worker (Redis optional) | Do not over-engineer |
| Validation | Official HL7 FHIR Validator (Java CLI) | Run in CI |
| Containers | Docker Compose | One command brings up everything |
| CI | GitHub Actions | Lint, unit, validator, compose integration test |
| FHIR version | Start with **R4** | Widely deployed; confirm before choosing **[VERIFY]** |

---

## 5. Features (prioritized)

### MVP (must have)
- [ ] `docker compose up` starts Orthanc, HAPI FHIR, integration service, inference stub
- [ ] Load synthetic patients from Synthea into HAPI FHIR
- [ ] MLLP listener that receives HL7 v2 ORM, validates it, returns **ACK** (AA / AE / AR)
- [ ] ORM mapped to a FHIR **ServiceRequest** (linked to the Patient)
- [ ] Modality simulator sends a DICOM study to Orthanc
- [ ] Study-stable event triggers matching by Accession Number
- [ ] FHIR **ImagingStudy** created and linked to the ServiceRequest
- [ ] Inference service returns **DICOM-SEG** + volume (stub model)
- [ ] Results published as FHIR **Observation** (volume) and **DiagnosticReport** (status `preliminary`)
- [ ] HL7 v2 **ORU** sent back to a mock RIS

### v1 (production-style engineering, this is what makes it stand out)
- [ ] **Idempotency**: key on StudyInstanceUID + model version, so duplicates never produce duplicate results
- [ ] **Retries with backoff** and a **dead-letter queue** for failed messages
- [ ] **Out-of-order handling**: study arrives before order, and order arrives before study
- [ ] **Provenance + Device** resources recording model name and version
- [ ] **AuditEvent** logging for every access and write
- [ ] **OAuth2** protecting the integration API and FHIR access
- [ ] **Structured logging** with correlation IDs; basic metrics endpoint
- [ ] **FHIR validation in CI** against the HL7 validator
- [ ] **Conformance statement** (what messages and resources you accept and send, like a DICOM conformance statement)
- [ ] Failure tests (see section 7)

### Stretch
- [ ] Real nnU-Net/MONAI model replaces the stub
- [ ] Uncertainty map saved as an additional DICOM object and referenced in the report
- [ ] OHIF viewer showing the segmentation
- [ ] FHIR Subscription (or polling) so downstream systems get notified **[VERIFY]** subscription support in your HAPI version
- [ ] Support both HL7 v2 and native FHIR ServiceRequest as order sources
- [ ] De-identification step for any data leaving the "hospital"

---

## 6. Repository structure

```
medbridge/
  README.md
  docker-compose.yml
  docs/
    architecture.md
    conformance-statement.md
    message-mappings.md        # HL7 v2 field -> FHIR element tables
    failure-modes.md
    decisions/                 # short ADRs
  services/
    integration/               # FastAPI app, MLLP listener, workers
    inference/                 # stub first, real model later
    simulators/
      ris_hl7/                 # sends ORM, receives ORU
      modality/                # sends DICOM to Orthanc
  fhir/
    profiles-and-examples/     # example resources used in tests
  data/
    synthea-config/
    README.md                  # data sources and licensing notes
  tests/
    unit/
    integration/
    failure/
  .github/workflows/ci.yml
```

---

## 7. Testing and failure scenarios

Write these as automated tests. They are the core of the "production" signal.

| Scenario | Expected behavior |
|---|---|
| Malformed HL7 v2 message | AR/AE ACK, logged, nothing written to FHIR |
| Duplicate ORM | Idempotent, no duplicate ServiceRequest |
| Study arrives before order | Held, matched when the order arrives, with a timeout |
| Order with no study | Remains pending, alert after timeout |
| FHIR server down | Retries with backoff, then dead-letter queue |
| Inference container crashes | Job marked failed, retried, then escalated |
| Duplicate DICOM send | Study not reprocessed |
| Invalid FHIR resource | Blocked by validation, logged with details |
| Expired or missing OAuth token | Rejected, AuditEvent recorded |

---

## 8. Data and ethics

- Use **only synthetic patients** (Synthea) and public research imaging data (BraTS or your own converted dataset). **Never** use real patient data or send anything real to public test servers.
- Check the license and data-use terms of every dataset before publishing results or demos.
- Do not upload images to public FHIR sandboxes.

---

## 9. Timeline (8 weeks, adjust to your daily hours)

**Day 1 (today)**
1. Create the repo, README skeleton and `docker-compose.yml`.
2. Start Orthanc and HAPI FHIR locally; confirm both respond.
3. Generate a handful of Synthea patients and load them into HAPI.
4. Convert one BraTS case to DICOM (reuse your existing conversion code) and send it to Orthanc.
5. Commit. You now have a running skeleton.

**Week 1: HL7 v2 in**
- Hand-write an ADT and an ORM message to understand segments (MSH, PID, PV1, ORC, OBR).
- Build the MLLP listener and the ACK logic.
- Map ORM to FHIR ServiceRequest; document the mapping in `docs/message-mappings.md`.

**Week 2: Study arrival and matching**
- React to Orthanc's study-stable event **[VERIFY]** the exact event mechanism (plugin callback or polling).
- Match by Accession Number; create ImagingStudy.
- Handle both arrival orders (order first, study first).

**Week 3: Inference contract and stub**
- Define the inference API (input study, output SEG + JSON).
- Implement the stub and generate a valid DICOM-SEG.
- Compute and verify tumor volume (units and voxel spacing).

**Week 4: Results out**
- Publish Observation, DiagnosticReport (`preliminary`), Provenance and Device.
- Choose coding systems for the volume Observation; verify the codes against a terminology source rather than guessing them.
- Build the ORU message and mock RIS receiver.

**Week 5: Reliability**
- Idempotency keys, retries, dead-letter queue, timeouts.
- Structured logging, correlation IDs, metrics.
- Write the failure tests from section 7.

**Week 6: Security and validation**
- Keycloak/OAuth2, AuditEvent.
- HL7 FHIR Validator in CI.
- Write the conformance statement.

**Week 7: Real model and viewer**
- Swap the stub for your nnU-Net/MONAI model (or whichever is ready).
- Connect OHIF; add uncertainty if time allows.

**Week 8: Polish and release**
- README with architecture diagram, quick start and a demo GIF.
- 3-5 minute demo video.
- Technical write-up (blog or preprint draft).
- Tag `v1.0.0`.

---

## 10. Definition of done

- A new user can run one command and watch a full order → study → AI result → report cycle.
- CI is green: unit, integration, failure tests and FHIR validation.
- Every failure scenario in section 7 has a passing test.
- Documentation includes the architecture, message mappings, conformance statement and known limitations.
- The README states clearly that it is a simulation.

---

## 11. Daily rhythm for this project

- 1.5 to 3 hours of focused build time.
- Commit at least once per day, however small.
- Friday: update docs and write a short progress note.
- Keep a decision log (`docs/decisions/`) for why you chose each design; it doubles as interview preparation.

---

## 12. CV bullet drafts (keep them honest)

- Built a containerized simulated-hospital integration platform connecting HL7 v2 (MLLP), DICOM (Orthanc) and FHIR (HAPI) around an AI tumor segmentation service.
- Implemented idempotent, retry-safe message processing with dead-letter handling, OAuth2 access control and FHIR AuditEvent logging.
- Validated all outgoing FHIR resources against the official HL7 validator in CI and documented a conformance statement.

Adjust the claims to match what you actually finish.

---

## 13. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Scope creep | Finish the MVP with the stub before touching stretch goals |
| Model not ready | Stub keeps the pipeline unblocked |
| Standards are large | Implement only the resources and messages listed; document what you skip |
| Tool versions change | Pin versions; record them in the README |
| Too much infrastructure | Prefer a simple Postgres-backed worker over adding many services |

---

## 14. Learning resources (verify URLs before relying on them)

- HL7 FHIR specification: hl7.org/fhir (Overview, RESTful API, ImagingStudy, DiagnosticReport, Observation, Provenance, AuditEvent)
- SMART App Launch: hl7.org/fhir/smart-app-launch
- HAPI FHIR: hapifhir.io
- Synthea: synthetichealth.github.io/synthea
- Orthanc Book: orthanc.uclouvain.be/book
- OHIF Viewer: ohif.org
- DICOM standard: dicomstandard.org
- IHE (workflow profiles, including a possible AI results profile **[VERIFY]**): ihe.net
- HL7 v2: hl7.org (check which parts of the v2 specification are freely available **[VERIFY]**)
- nnU-Net: Isensee et al., *Nature Methods* 2021, vol. 18
- BraTS: Bakas et al., arXiv:1811.02629 **[VERIFY]** the identifier

---

## 15. Open questions to resolve early

1. Which HIS/PACS/RIS vendors do the hospitals near you actually use, and which interfaces do they expose (HL7 v2, proprietary, none)? This decides how reusable the project is for the startup.
2. Which of your three friends owns which part (viewer, backend, ML, clinical and regulatory research)?
3. Which compute resources will run model training and inference?
