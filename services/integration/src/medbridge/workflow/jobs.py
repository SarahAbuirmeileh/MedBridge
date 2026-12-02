"""Step 3: run AI jobs. Each step of process_job is resumable (state lives in jobs.data)."""

import base64
import json
import logging
import time
import uuid

from medbridge import config
from medbridge.clients import fhir, orthanc
from medbridge.clients import inference as ai
from medbridge.hl7 import ack_result, build_oru, send_mllp
from medbridge.persistence import db
from medbridge.utils.time import iso_now
from medbridge.workflow.notify import notify_his

# standard terminology system used to represent measurement units in FHIR.
UCUM = "http://unitsofmeasure.org"

log = logging.getLogger(__name__)


def run_jobs():
    # Run AI jobs
    for job in db.query("SELECT * FROM jobs WHERE status='queued' AND next_try<=? ORDER BY created_at", (time.time(),)):
        try:
            process_job(job)
            db.execute("UPDATE jobs SET status='done', last_error='' WHERE job_key=?", (job["job_key"],))
            log.info(f"[job] done {job['job_key']}")

        except ai.PermanentError as e:
            _fail(job, str(e), dead=True)

        except Exception as e:
            log.exception("[job] unexpected error in %s", job["job_key"])
            _fail(job, f"{e.__class__.__name__}: {e}", dead=job["attempts"] + 1 >= config.MAX_ATTEMPTS)


def _fail(job, error, dead):
    attempts = job["attempts"] + 1
    delay = min(5 * 2**attempts, 300)  # 10s, 20s, 40s ... capped at 5 min

    db.execute(
        "UPDATE jobs SET attempts=?, last_error=?, status=?, next_try=? WHERE job_key=?",
        (attempts, error[:500], "dead" if dead else "queued", time.time() + delay, job["job_key"]),
    )

    if dead:
        log.error("[job] DEAD-LETTER %s: %s", job["job_key"], error)
    else:
        log.warning("[job] retry in %ds %s: %s", delay, job["job_key"], error)


def _save(job_key, data):
    db.execute("UPDATE jobs SET data=? WHERE job_key=?", (json.dumps(data), job_key))


def process_job(job):
    """Three steps, each skipped if an earlier attempt already finished it (
    state lives in jobs.data)."""
    # Data: store info about which step has completed:
    # AI , storage into orthanc, FHIR recourse creation
    data = json.loads(job["data"])
    study = db.query("SELECT * FROM studies WHERE study_uid=?", (job["study_uid"],))[0]
    order = db.query("SELECT * FROM orders WHERE accession=?", (job["accession"],))[0]

    # step 1: AI, then the DICOM-SEG goes back into the same study in Orthanc (OHIF finds it there)
    if "ai" not in data:
        notify_his(job["accession"], "AI_RUNNING")
        # Returns DICOM-SEG file encoded in Base64
        segmented = ai.segment(orthanc.archive(study["orthanc_id"]))
        seg_id = None

        if segmented.get("seg_dicom_base64"):
            # Decode the Base64 into it's original data and store it in orthanc, and get orthanc id
            seg_id = orthanc.store(base64.b64decode(segmented["seg_dicom_base64"]))["ID"]

        data["ai"] = {
            k: segmented[k] for k in ("model", "volume_ml", "voxel_count", "warnings", "seg_sop_instance_uid")
        }

        data["ai"]["seg_orthanc_id"] = seg_id
        # Save to DB
        _save(job["job_key"], data)

    res = data["ai"]

    if "fhir" not in data:
        patient = {"reference": f"Patient/{order['patient_ref']}"}
        sr = {"reference": f"ServiceRequest/{order['servicerequest_id']}"}
        m = res["model"]

        # To store info about AI model
        device = {
            "resourceType": "Device",
            "status": "active",
            "deviceName": [{"name": m["name"], "type": "model-name"}],
            "version": [{"value": m["version"]}],
            "identifier": [{"system": config.MODEL_SYSTEM, "value": f"{m['name']}@{m['version']}"}],
        }

        dev_id = fhir.find_or_create(device, config.MODEL_SYSTEM, f"{m['name']}@{m['version']}")

        obs = {
            "resourceType": "Observation",
            "status": "preliminary",
            "category": [
                {
                    "coding": [
                        {"system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": "imaging"}
                    ]
                }
            ],
            # Local code on purpose. Look up a standard code (LOINC/SNOMED) before publishing this.
            "code": {"coding": [{"system": config.LOCAL_CODES, "code": "TUMOR-VOL", "display": "Tumor volume (AI)"}]},
            "subject": patient,
            "basedOn": [sr],
            "derivedFrom": [{"reference": f"ImagingStudy/{study['imagingstudy_id']}"}],
            "effectiveDateTime": iso_now(),
            "device": {"reference": f"Device/{dev_id}"},
            "valueQuantity": {"value": round(res["volume_ml"], 3), "unit": "mL", "system": UCUM, "code": "mL"},
        }

        obs_id = fhir.create(obs)
        report = {
            "resourceType": "DiagnosticReport",
            "status": "preliminary",
            "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/v2-0074", "code": "RAD"}]}],
            "code": {"coding": [{"system": config.LOCAL_CODES, "code": "AI-SEG", "display": "AI tumor segmentation"}]},
            "subject": patient,
            "basedOn": [sr],
            "effectiveDateTime": iso_now(),
            "issued": iso_now(),
            "imagingStudy": [{"reference": f"ImagingStudy/{study['imagingstudy_id']}"}],
            "result": [{"reference": f"Observation/{obs_id}"}],
            "conclusion": f"Automated tumor volume {res['volume_ml']:.3f} mL ({m['name']} {m['version']}). "
            "Preliminary, simulation only.",
        }
        dr_id = fhir.create(report)
        prov = {
            "resourceType": "Provenance",
            "target": [{"reference": f"Observation/{obs_id}"}, {"reference": f"DiagnosticReport/{dr_id}"}],
            "recorded": iso_now(),
            "agent": [{"who": {"reference": f"Device/{dev_id}"}}],
        }

        data["fhir"] = {"device": dev_id, "observation": obs_id, "report": dr_id, "provenance": fhir.create(prov)}
        _save(job["job_key"], data)

    # step 3: HL7 ORU back to the hospital system
    if not data.get("oru_sent"):
        oru = build_oru(order, res["volume_ml"], res["model"], "ORU" + uuid.uuid4().hex[:12])

        code, text = ack_result(send_mllp(oru, config.ORU_HOST, config.ORU_PORT))

        if code not in ("AA", "CA"):
            raise RuntimeError(f"ORU rejected: {code} {text}")

        data["oru_sent"] = True
        _save(job["job_key"], data)
