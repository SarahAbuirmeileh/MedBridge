# MedBridge: workflow cycle and build guide

Simulation only. Not a clinical system, and nothing here has been validated for real patient care.

How to use this guide: Part 1 explains the whole cycle once. Part 2 is the build order. You write each block yourself, run its "done when" test, commit, and only then move on. The blocks are ordered so that every block depends only on blocks above it. That is the main design rule of the project: lower layers never import higher ones.

---

## Part 1. The workflow cycle

### 1.1 The story in one paragraph

A doctor orders a brain scan in the HIS. The HIS sends an HL7 v2 ORM message to MedBridge. MedBridge validates it, records it as a FHIR `ServiceRequest`, forwards it to the RIS, and relays the RIS answer. The RIS later reports the exam as completed. The scanner sends the DICOM study to Orthanc. MedBridge notices the new study, finds the order with the same Accession Number, and records a FHIR `ImagingStudy`. It sends the study to the AI service, which returns a DICOM-SEG, a tumor volume and model information. MedBridge stores the SEG back in Orthanc, records the result as FHIR `Observation`, `DiagnosticReport` and `Provenance`, and sends an HL7 ORU message back to the hospital system. The viewer (OHIF) can then show the scan with the segmentation.

### 1.2 Sequence

```mermaid
sequenceDiagram
    participant HIS
    participant MB as MedBridge
    participant FHIR as HAPI FHIR
    participant RIS
    participant PACS as Orthanc
    participant AI as AI service
    HIS->>MB: ORM^O01 (ORC-1=NW, OBR-18=accession)
    MB->>FHIR: ServiceRequest (idempotent on accession)
    MB->>RIS: forward ORM
    RIS-->>MB: ACK
    MB-->>HIS: ACK (relayed)
    RIS->>MB: ORM^O01 (ORC-1=SC, ORC-5=CM)
    MB-->>RIS: ACK
    Note over PACS: scanner sends DICOM study
    MB->>PACS: poll /changes (StableStudy)
    MB->>MB: match study to order by accession
    MB->>FHIR: ImagingStudy
    MB->>PACS: GET study archive (zip)
    MB->>AI: POST /v1/segment
    AI-->>MB: SEG + volume + model info
    MB->>PACS: store SEG in same study
    MB->>FHIR: Device, Observation, DiagnosticReport, Provenance
    MB->>HIS: ORU^R01 (volume as OBX)
    HIS-->>MB: ACK
```

### 1.3 Step table

| # | Event | Protocol | Handled by | State change | If it fails |
|---|---|---|---|---|---|
| 1 | Order arrives | HL7 v2 over MLLP | MLLP server, order intake | `orders` row, FHIR ServiceRequest | Return AE, sender resends |
| 2 | Order forwarded | MLLP | order intake | `orders.forwarded = 1` | Return AE, resend is safe |
| 3 | Exam status update | HL7 SC | order intake | `orders.exam_status`, filler number | Return AE or AR |
| 4 | Study arrives | DICOM into Orthanc | Orthanc | none in MedBridge yet | n/a |
| 5 | Study noticed | REST `/changes` | Orthanc poller | `studies` row, status `pending` | Retry next tick, cursor not advanced |
| 6 | Study matched | internal | reconciler | study `matched`, order `matched`, ImagingStudy, job `queued` | Study stays `pending`, alert on timeout |
| 7 | AI inference | REST | job engine | `jobs.data.ai` | Retry with backoff, then dead letter |
| 8 | SEG stored | REST to Orthanc | job engine | SEG in the same study | same job retry |
| 9 | FHIR results | REST to HAPI | job engine | `jobs.data.fhir` | same job retry |
| 10 | ORU sent | HL7 v2 over MLLP | job engine | `jobs.data.oru_sent`, job `done` | same job retry |

### 1.4 State machines

```
order:   pending ------------------------------> matched
                 (study with same accession, patient ok)

study:   pending --> matched
                 \-> mismatch   (patient ids differ, blocked, needs a human)
         ignored                (no accession in the DICOM header)

job:     queued --> done
                 \-> queued (attempt+1, wait longer) --> ... --> dead (dead letter)
```

### 1.5 Four principles behind every block

1. **Idempotency on a business key.** The same order or study can arrive twice. The accession number identifies an order. The study UID plus model version identifies a job. "Create" operations first look for an existing record.
2. **At-least-once delivery plus retries.** Senders resend until they get an ACK. Workers retry until success or dead letter. Therefore every step must be safe to repeat.
3. **State in a database, not in memory.** A restart must lose nothing. This is also why a job stores the result of each finished step.
4. **The ACK is a contract.** AA means "I have it, do not resend". AE means "I could not process it, resend later". AR means "I reject this, resending will not help". Choose the code by asking what you want the sender to do next.

---

## Part 2. Repository skeleton

```text
medbridge/
├── README.md
├── docker-compose.yml
├── services/
│   ├── integration/
│   │   ├── config.py            block 1
│   │   ├── db.py                block 2
│   │   ├── hl7_utils.py         block 3
│   │   ├── main.py              block 4 (MLLP server) and process entry point
│   │   ├── fhir_client.py       block 5
│   │   ├── orders.py            block 6
│   │   ├── orthanc_client.py    block 7
│   │   ├── workflow.py          blocks 7, 8, 10, 11, 12, 13 (split later)
│   │   └── inference_client.py  block 10
│   ├── inference/
│   │   ├── app.py               block 9
│   │   └── threshold_model.py   block 9
│   └── simulators/              your HIS and RIS
├── tests/
│   ├── unit/                    blocks 2, 3, 9
│   ├── integration/             blocks 4 to 12
│   └── failure/                 Part 3
└── docs/                        mappings, decisions, conformance statement
```

Create the empty folders and a first commit before writing any code.

---

## Part 3. Build blocks

Each block has: purpose, what you write, rules and traps, and a "done when" test. Write the test first when you can.

### Block 1. `config.py`: settings from the environment

**Purpose.** Every host, port and URL in one place, overridable without editing code.

**You write.** Constants read with `os.getenv(name, default)`: MLLP listen port, RIS host and port, ORU host and port, FHIR base URL, Orthanc URL and optional credentials, inference URL, database path, polling interval, max retry attempts, pending timeout.

**Rules.** No secrets in code. Strip trailing slashes from base URLs so you never build `//` paths. Local identifier systems (`urn:medbridge:accession` and so on) also live here because several modules need the same string.

**Done when.** `python -c "import config; print(config.FHIR_BASE)"` prints the default, and prints your override when you set the variable.

### Block 2. `db.py`: the state store

**Purpose.** Remember orders, studies, jobs and one cursor across restarts, and make duplicates impossible.

**Concepts.** A primary key or unique constraint is your idempotency guarantee. `INSERT OR IGNORE` (SQLite) turns a duplicate into a no-op. Use SQLite now. The interface you design should hide the engine so PostgreSQL (`psycopg`) can replace it later.

**Tables and why each column exists.**

| Table | Key | Columns you need | Why |
|---|---|---|---|
| `orders` | accession | patient id from PID-3, FHIR Patient reference, ServiceRequest id, placer and filler numbers, service code and text, the raw PID segment, sender app and facility, status, exam status, `forwarded`, `alerted`, created time | Matching, the ORU needs the original PID and sender, forwarding must not repeat |
| `studies` | study UID | Orthanc id, accession, DICOM PatientID, status, ImagingStudy id, `alerted`, created time | Matching and timeouts |
| `jobs` | study UID + model + version | accession, status, attempts, next try time, last error, JSON `data`, created time | Retry, dead letter, step-level resume |
| `kv` | key | value | The Orthanc change cursor |

**You write.** `init()` that creates the tables, `query(sql, args)` returning dicts, `execute(sql, args)`, and `kv_get` / `kv_set`.

**Rules and traps.**
- Always pass values as parameters (`?`). Never format values into the SQL string.
- Several threads will touch the database (one per MLLP connection, plus the worker). Use a lock and one short-lived connection per call, or a connection pool.
- Timestamps as epoch seconds make timeout arithmetic trivial.

**Done when.** A unit test inserts the same accession twice and finds one row. Stop and restart the process and the row is still there.

### Block 3. `hl7_utils.py`: HL7 v2 without a network

**Purpose.** Parse messages, read fields safely, build ACKs and ORUs. Pure functions only, so you can test them with no servers.

**Facts you must know.**
- Segments are separated by `\r`. Fields by `|`. Components by `^`. Repetitions by `~`.
- After `split("|")`, a normal segment has field N at index N. **MSH is shifted by one** because the field separator itself is MSH-1: MSH-3 is index 2, MSH-10 (control id) is index 9.
- MSA-1 is the acknowledgment code (AA, AE, AR), MSA-2 echoes the control id of the message you are answering.
- Result status in OBX-11 and OBR-25: `P` preliminary, `F` final.

**You write.**
```python
segments(msg) -> dict          # first occurrence of each segment, as a list of fields
f(parts, i) -> str             # safe field access, "" when absent
comp(field, i) -> str          # i-th component of the first repetition
esc(text) -> str               # remove HL7 delimiters from free text
make_ack(msg, code, text) -> str
build_oru(order, volume_ml, model, control_id) -> str
```

**Traps.** Free text that contains `|` or `^` corrupts the message, so escape it. An ACK must go back to whoever sent the message, so read the sender from MSH-3 and MSH-4 of the incoming message.

**Done when.** Unit tests: parse your real ORM from the HIS, an ORM with a missing OBR, and a message with a trailing newline. ACK for control id `X1` contains `MSA|AA|X1`. The ORU parses back with your own parser and the OBX-5 value equals the volume you passed.

### Block 4. MLLP server in `main.py`

**Purpose.** Receive HL7 over TCP and answer each message.

**Facts.** MLLP wraps a message as `0x0B` + message + `0x1C` + `0x0D`. TCP is a byte stream: one `recv` can hold half a message, one message, or three.

**You write.** A `socketserver.ThreadingTCPServer` handler that appends to a buffer, extracts every complete frame (ending in `0x1C 0x0D`), decodes it, calls `handle_message`, and writes the framed reply. A `send_mllp(message, host, port)` client in `hl7_utils.py` that sends a frame and reads until the end marker.

**Traps.**
- Keep the leftover bytes after the last complete frame in the buffer.
- If `handle_message` raises, the connection thread dies and the sender gets no ACK. Wrap the call and reply AE. (The first version of this project does not do this yet. It is a good first hardening task.)
- Set `allow_reuse_address` or you will get "address already in use" on every restart.

**Done when.** Using only `send_mllp` from a Python shell: one message gets an ACK, two messages on one connection get two ACKs, and a deliberately half-sent frame does not crash the server.

### Block 5. `fhir_client.py`: talking to HAPI

**Purpose.** Create and find FHIR resources over REST.

**Concepts.**
- Base URL `http://localhost:8080/fhir`, JSON content type `application/fhir+json`.
- A search is `GET /ServiceRequest?identifier=system|value` and returns a Bundle with `entry`.
- **Conditional create** is a POST with the header `If-None-Exist: identifier=system|value`. The server creates the resource only if no match exists.
- A new resource id comes back in the `Location` header or the response body.

**You write.**
```python
create(resource) -> id
find_or_create(resource, system, value) -> id    # search first, then conditional create
resolve_patient(pid_value) -> patient_id         # raise PatientNotFound
```
Raise an exception on any status code of 400 or above and include the response text. FHIR servers put the real reason in an `OperationOutcome` in the body.

**Trap.** How the HIS stored the patient decides how you find it. `resolve_patient` is the one function that is specific to your simulation. Decide and document the rule (identifier search, then logical id fallback is what the first version does).

**Done when.** Calling `find_or_create` twice with the same accession leaves exactly one ServiceRequest in HAPI.

### Block 6. `orders.py`: order intake

**Purpose.** Turn a validated ORM into a ServiceRequest and a database row, and answer correctly.

**Validation, in order.** Message type is ORM, else AR. PID, ORC and OBR exist, else AE. Accession (OBR-18) exists, else AE. Patient id (PID-3) exists, else AE.

**Mapping you document in `docs/message-mappings.md`.**

| HL7 | FHIR `ServiceRequest` |
|---|---|
| ORC-1 = NW | `status = active`, `intent = order` |
| PID-3 (first component) | `subject` = Patient reference, found by `resolve_patient` |
| OBR-18 | `identifier` with type code `ACSN` (v2-0203) and your accession system |
| ORC-2 | second `identifier`, placer order number |
| OBR-4 | `code` (local code system for now) |

**Order of work for a new order.** Validate, write FHIR (idempotent), forward to the RIS, then ACK. Failures before the RIS step return AE, so the HIS resends and nothing is duplicated. A `forwarded` flag stops a second forward when the HIS resends after the RIS step succeeded.

**ACK table.**

| Situation | Code |
|---|---|
| Accepted and forwarded | whatever the RIS returned (AA) |
| Duplicate, already forwarded | AA with a note |
| FHIR down, RIS down, patient unknown | AE |
| Wrong message type, unsupported order control | AR |

**SC messages.** Store `ORC-5` as the exam status and `ORC-3` as the filler order number (the RIS assigns it). The ORU needs the filler number.

**Done when.** Send the same ORM twice: one ServiceRequest, two AA. Send an ORM for a patient that does not exist: AE and no ServiceRequest. Stop HAPI, send an ORM: AE. Start HAPI, resend: AA.

### Block 7. `orthanc_client.py` and the study poller

**Purpose.** Learn when a new study is complete.

**Facts.** Orthanc records changes with increasing sequence numbers. `GET /changes?since=N&limit=100` returns `Changes`, `Done` and `Last`. A `StableStudy` change appears after a study has received no new instance for the stable age (60 seconds by default). Verify this value in your own Orthanc configuration.

**You write.** Client functions `changes`, `study`, `instance_count`, `archive` (the study as a zip) and `store` (POST a DICOM file to `/instances`). Then `poll_orthanc()`: read the cursor from the `kv` table, fetch changes, call `register_study` for each `StableStudy`, save `Last` as the new cursor, repeat until `Done`.

**Rules and traps.**
- Save the cursor only after the batch is processed.
- `register_study` must be idempotent (insert or ignore). The same study becomes stable again when you store the SEG in it, and that must not start new work.
- A DICOM study without an Accession Number gets status `ignored` and a log line.
- Orthanc may answer 401 or 403 if authentication or remote access is configured. Your logs should print the status code and URL, not just "error".

**Done when.** Upload a study with the modality simulator. Within about a minute a row appears in `studies`. Restart MedBridge: no duplicate row.

### Block 8. Matching (`reconcile`)

**Purpose.** Join orders and studies, in either arrival order.

**Decision table, evaluated for every `pending` study on every tick.**

| Condition | Action |
|---|---|
| No order with this accession yet | Leave pending (the order may arrive later) |
| Order found, patient ids differ | Alert, set `mismatch`, do not process |
| Order found, AI service unreachable | Log a clear message, leave pending |
| Order found, patient ok, AI reachable | Create ImagingStudy (idempotent), mark both rows `matched`, enqueue a job |

**Design notes.**
- Because you re-check pending studies on every tick, "scan before order" needs no special code.
- The job key includes the model name and version. Replacing the model later reprocesses each study once, which is what you want.
- `ImagingStudy.identifier` uses system `urn:dicom:uid` with the study UID written as `urn:oid:<uid>` (check the ImagingStudy page of the FHIR specification). `basedOn` points to the ServiceRequest.

**Trap.** Never return silently. Every early exit prints a reason. This project lost time to one silent `return`.

**Done when.** Both sequences work: order then study, and study then order. A study with the wrong PatientID is blocked with an alert.

### Block 9. The inference service (`services/inference`)

**Purpose.** An independent service whose interface does not change when the model does.

**Contract (write this down before coding).**

```
POST /v1/segment      multipart field "study": zip of the DICOM instances of one study
  200 -> { model: {name, version, kind}, study_instance_uid, source_series_uid,
           voxel_count, voxel_volume_mm3, volume_mm3, volume_ml, warnings[],
           seg_sop_instance_uid, seg_dicom_base64 }
  422 -> input problem, retrying will not help
GET  /health          -> { status, model, version }
```

**Pipeline inside the service.**
1. Read the zip, skip anything that is not DICOM, skip existing SEG objects (otherwise a processed study feeds its own output back in), keep objects that have pixel data.
2. Choose the series (placeholder rule: most slices).
3. Sort the slices along the slice normal: the cross product of the row and column direction cosines in `ImageOrientationPatient`, projected on `ImagePositionPatient`.
4. Build the voxel volume: `PixelSpacing[0] * PixelSpacing[1] * slice_gap`. Take the slice gap from the sorted positions, not from `SliceThickness`, which can disagree with the real spacing. Warn if gaps are not uniform.
5. Apply rescale slope and intercept to get real values.
6. `predict_mask(volume)`. Placeholder: threshold at mean + k·std of the non-zero voxels, keep the largest connected component (`scipy.ndimage.label`).
7. Encode the mask as a DICOM-SEG with `highdicom` (source images and mask in the same slice order). Verify the segment codes and the algorithm family in the highdicom documentation and the DICOM standard, not from memory.
8. `volume_ml = voxel_count * voxel_volume_mm3 / 1000`.

**Traps.**
- Empty mask: do not try to build a SEG, return volume 0 and a warning.
- A bad input should be a 422, a crash is a 500. The job engine treats them differently.
- Placeholder output is not a measurement. Do not quote its volume.

**Done when (phantom test).** Generate a synthetic series with a bright sphere of known radius and known voxel size. The computed volume should match `4/3 π r³` within discretization error. Reload the SEG with `pydicom`, check modality, frame count and that its StudyInstanceUID equals the source study.

### Block 10. Job engine and `inference_client.py`

**Purpose.** Run work reliably.

**Loop (each tick).** `poll_orthanc`, `reconcile`, `run_jobs`, `check_timeouts`, then sleep. A failing step must never kill the loop: catch, log with the real error, continue.

**`run_jobs`.** Select jobs that are `queued` with `next_try <= now`. Run each. On success mark `done`. On a permanent error (inference 422) go straight to `dead`. On any other error increase `attempts`, store the error text, schedule `next_try = now + min(base * 2**attempts, cap)`, and mark `dead` after the maximum attempts.

**Step-level resume.** Store the result of each completed step in `jobs.data` (JSON): `ai`, `fhir`, `oru_sent`. On retry, skip finished steps. This is why a retry after "ORU failed" does not create a second Observation.

**Traps.** Five attempts with short backoff is only a couple of minutes, which is too short for a service that is down for a while. Make the limit configurable. A command that moves dead jobs back to `queued` is useful and small.

**Done when.** Stop the AI service, add a study, watch retries with growing delay in the log. Start the AI service, the job finishes. Keep it down long enough to exhaust the attempts and confirm `dead` plus a readable `last_error`.

### Block 11. FHIR result resources

**Resource graph.**

```
ServiceRequest <-- ImagingStudy (basedOn)
ServiceRequest <-- Observation  (basedOn)  --derivedFrom--> ImagingStudy
                                  device  --> Device (the model)
ServiceRequest <-- DiagnosticReport (basedOn, result -> Observation, imagingStudy -> ImagingStudy)
Provenance (target: Observation + DiagnosticReport, agent.who: Device)
```

**Fields to decide yourself.**
- `Observation.status` and `DiagnosticReport.status`: `preliminary` (an AI output without clinician review).
- `Observation.valueQuantity`: value, unit `mL`, UCUM system `http://unitsofmeasure.org`, code `mL`.
- `Device`: `deviceName` with the model name, `version`, identified by name and version so it is created once (use `find_or_create`).
- **Observation code.** The first version uses a local code. Replace it with a standard code only after checking a terminology source (LOINC or SNOMED CT browsers). Do not guess a code.

**Done when.** Each resource saves without errors, the references resolve (open the DiagnosticReport JSON and follow `result`), and a retry does not create duplicates.

### Block 12. ORU result message

**Purpose.** Send the result to the hospital system.

**Structure.** `MSH` (ORU^R01, new control id each time, receiver = original sender), the original `PID` segment, `ORC|RE|placer|filler`, `OBR` (service code, accession in OBR-18, result status `P` in OBR-25), `OBX|1|NM|...|value|mL^milliliter^UCUM|||||P` for the volume, and a text `OBX` naming the model and saying it is preliminary.

**Rule.** Treat any acknowledgment other than AA or CA as failure and raise, so the job engine retries.

**Done when.** `tools/oru_receiver.py` prints the ORU. Parse it with your own parser and compare each value with the job result. Stop the receiver, process a study, see retries, start the receiver, see delivery.

### Block 13. Timeouts and alerts

**Purpose.** Silence must become a visible event.

Orders still `pending` after the timeout, and studies still `pending` after the timeout, are logged once (`alerted` flag) and shown in a status view. Set a small timeout while testing.

**Done when.** Send an order and no study, wait for the alert. Upload a study with no order, wait for the alert.

### Block 14. Hardening (Level 2 of your plan)

Do these in this order, one commit each.

1. MLLP handler catches everything and returns AE.
2. Structured JSON logs with a correlation id (use the accession) in every line of an order's life.
3. A `/metrics` or `/status` endpoint: counts of orders, studies and jobs by status.
4. A tool to list and retry dead jobs.
5. Move state to PostgreSQL.
6. Docker Compose for all services, one command to start.
7. Keycloak and OAuth2 on the integration API and on FHIR access (client credentials for service-to-service calls).
8. FHIR `AuditEvent` records for key writes.
9. HL7 FHIR Validator in CI against the outgoing resources.
10. Conformance statement: which messages and resources you accept and send, and what you do not support.

### Block 15. Real model and viewer

Replace `predict_mask` (nnU-Net or MONAI), bump the model version, keep the contract. Connect OHIF to Orthanc through DICOMweb and confirm the SEG overlays on the scan. Optional: uncertainty map as an extra DICOM object.

---

## Part 4. Failure test matrix

| Situation | Expected behavior | Block |
|---|---|---|
| Invalid HL7 message | AE or AR, nothing created | 3, 6 |
| Same order twice | One ServiceRequest | 5, 6 |
| Scan before order | Pending, matched when order arrives | 8 |
| Order, no scan | Alert after timeout | 13 |
| FHIR server down | AE for orders, retry for jobs | 6, 10 |
| AI service down | Retry, then dead letter | 10 |
| Same study twice | One job | 7, 8 |
| Wrong patient on the study | Blocked, alert | 8 |
| ORU receiver down | Retry, step resume | 10, 12 |
| Token missing or expired | Rejected, event recorded | 14 |

---

## Part 5. Lessons from the first run (keep these habits)

- **Print the reason for every decision and every early return.** A study stayed `pending` silently because the AI service was not running. The fix was one log line.
- **Log the real exception, not a category.** "service unavailable" hid an Orthanc authentication or access error. Print the exception text and URL.
- **Separate "step finished" from "job finished".** Three jobs died on the last step (receiver not running) and the earlier steps did not repeat when they were revived.
- **Numbers from a placeholder model are test data.** The pipeline carrying a volume proves integration, not segmentation.

---

## References

I did not re-open every link in this session. The first two I checked while building the project. Verify details in the current versions.

- highdicom segmentation documentation: https://github.com/ImagingDataCommons/highdicom/blob/master/docs/seg.rst
- DICOM PS3.3, segmentation image module (C.8.20.2): https://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_C.8.20.2.html
- HL7 FHIR R4 specification (ServiceRequest, ImagingStudy, Observation, DiagnosticReport, Provenance, Device, AuditEvent): https://hl7.org/fhir/R4/
- FHIR REST: conditional create and search, in the same specification: https://hl7.org/fhir/R4/http.html
- HAPI FHIR documentation: https://hapifhir.io/
- Orthanc Book (REST API, configuration, DICOMweb plugin): https://orthanc.uclouvain.be/book/
- IHE Radiology profiles (scheduled workflow, accession number usage): https://profiles.ihe.net/RAD/
- HL7 v2 (ORM, ORU, ACK, MLLP): https://www.hl7.org/ (the v2 specification itself needs HL7 membership or a licensed copy, so I have no freely readable link to give)
- Orthanc StableAge default of 60 seconds, the use of OBR-18 for the accession number, and the `urn:dicom:uid` identifier convention come from my own knowledge. Confirm them in the sources above before you rely on them in documentation.
