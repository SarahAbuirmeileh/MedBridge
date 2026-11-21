"""Background worker: Orthanc polling -> matching -> AI job -> FHIR results -> ORU."""
import base64
import json
import time
import traceback
import uuid
from datetime import datetime, timezone

import requests

import config
import db
import fhir_client as fhir
import inference_client as ai
import orthanc_client as orthanc
from hl7_utils import ack_result, build_oru, send_mllp

# standard terminology system used to represent measurement units in FHIR.
UCUM = "http://unitsofmeasure.org"


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ------------------------------------------------------------------ 1. new studies from Orthanc
def poll_orthanc():
    """Orthanc raises a StableStudy change once a study has received no new instance for StableAge seconds
    (60 by default). We read /changes with a stored cursor, so nothing is lost across restarts."""
    # Detecting new studies from Orthanc
    
    
    # Orthanc maintains a sequence of changes
    # MedBridge stores the last processed sequence number in the db
    since = int(db.kv_get("orthanc_seq", 0))
    
    while True:
        # Give 100 changes after this seq. num
        batch = orthanc.changes(since, 100)
        for ch in batch["Changes"]:
            # StableStudy : a study that orthanc has not received a changes for 60 sec 
            # -> default, we might change 60
            if ch["ChangeType"] == "StableStudy":
                register_study(ch["ID"])
        
        # Update the last processed seq in DB
        since = batch["Last"]
        db.kv_set("orthanc_seq", since)
        
        if batch["Done"]:
            return


def register_study(orthanc_id: str):
    # when a new study arrives, extract its identifiers and register it in MedBridge's db
    study = orthanc.study(orthanc_id)
    
    tags, ptags = study.get("MainDicomTags", {}), study.get("PatientMainDicomTags", {})
    uid, accession = tags.get("StudyInstanceUID"), tags.get("AccessionNumber", "")
    
    # We ignore it if we cannot match it with accession num
    status = "pending" if accession else "ignored"
    n = db.execute(
        "INSERT OR IGNORE INTO studies(study_uid,orthanc_id,accession,pid_value,status,created_at) "
        "VALUES(?,?,?,?,?,?)",
        (uid, orthanc_id, accession, ptags.get("PatientID", ""), status, time.time()))
    if n:
        print(f"[study] {uid} accession '{accession}' -> {status}")


def reconcile():
    """Order first or scan first, the result is the same: pending studies are re-checked on every tick."""
    # match studies in orthanc and orders from HIS
    for study in db.query("SELECT * FROM studies WHERE status='pending'"):
        orders = db.query("SELECT * FROM orders WHERE accession=?", (study["accession"],))
        
        if not orders:
            continue
        order = orders[0]
        
        # compare P_ID in order and study -> put status=mismatch if not identical
        if config.STRICT_PATIENT_CHECK and order["pid_value"] != study["pid_value"]:
            print(f"[ALERT] accession {study['accession']}: order patient '{order['pid_value']}' != "
                  f"DICOM PatientID '{study['pid_value']}'. Study blocked (STRICT_PATIENT_CHECK).")
            db.execute("UPDATE studies SET status='mismatch' WHERE study_uid=?", (study["study_uid"],))
            continue
        
        # Check id the AI model is alive
        try:
            model = ai.health()
        except requests.RequestException:
            return # AI service down: try again next tick
        
        # Create an ImagingStudy resource in FHIR
        st = orthanc.study(study["orthanc_id"])
        imaging = {
            "resourceType": "ImagingStudy", 
            "status": "available",
            "identifier": [{
                "system": config.DICOM_UID_SYSTEM, 
                "value": f"urn:oid:{study['study_uid']}"
                }],
            "subject": {
                "reference": f"Patient/{order['patient_ref']}"
                },
            "basedOn": [{
                "reference": f"ServiceRequest/{order['servicerequest_id']}"
                }],
            "numberOfSeries": len(st.get("Series", [])),
            "numberOfInstances": orthanc.instance_count(study["orthanc_id"]),
        }
        
        iid = fhir.find_or_create(imaging, config.DICOM_UID_SYSTEM, f"urn:oid:{study['study_uid']}")
        key = f"{study['study_uid']}|{model['model']}|{model['version']}"
        
        db.execute("UPDATE studies SET status='matched', imagingstudy_id=? WHERE study_uid=?", (iid, study["study_uid"]))
        db.execute("UPDATE orders SET status='matched' WHERE accession=?", (study["accession"],))
        db.execute("INSERT OR IGNORE INTO jobs(job_key,study_uid,accession,created_at) VALUES(?,?,?,?)",
                   (key, study["study_uid"], study["accession"], time.time()))
        
        print(f"[match] accession {study['accession']} -> ImagingStudy/{iid}, job {key}")
        notify_his(study["accession"], "SCANNED", study["study_uid"])


def run_jobs():
    # Run AI jobs
    for job in db.query(
        "SELECT * FROM jobs WHERE status='queued' AND next_try<=? ORDER BY created_at", 
        (time.time(),)
    ):
        try:
            process_job(job)
            db.execute(
                "UPDATE jobs SET status='done', last_error='' WHERE job_key=?", 
                (job["job_key"],)
                )
            print(f"[job] done {job['job_key']}")
        
        except ai.PermanentError as e:
            _fail(job, str(e), dead=True)
        
        except Exception as e:
            traceback.print_exc()
            _fail(job, f"{e.__class__.__name__}: {e}", dead=job["attempts"] + 1 >= config.MAX_ATTEMPTS)


def _fail(job, error, dead):
    attempts = job["attempts"] + 1
    delay = min(5 * 2 ** attempts, 300)                      # 10s, 20s, 40s ... capped at 5 min
    
    db.execute("UPDATE jobs SET attempts=?, last_error=?, status=?, next_try=? WHERE job_key=?",
               (attempts, error[:500], "dead" if dead else "queued", time.time() + delay, job["job_key"]))
    
    print(f"[job] {'DEAD-LETTER' if dead else 'retry in %ds' % delay} {job['job_key']}: {error}")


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
        device = {"resourceType": "Device", 
                  "status": "active",
                  "deviceName": [{"name": m["name"], "type": "model-name"}],
                  "version": [{"value": m["version"]}],
                  "identifier": [{"system": config.MODEL_SYSTEM, "value": f"{m['name']}@{m['version']}"}]}
        
        dev_id = fhir.find_or_create(device, config.MODEL_SYSTEM, f"{m['name']}@{m['version']}")
        
        obs = {"resourceType": "Observation", 
               "status": "preliminary",
               "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category",
                                         "code": "imaging"}]}],
               # Local code on purpose. Look up a standard code (LOINC/SNOMED) before publishing this.
               "code": {"coding": [{"system": config.LOCAL_CODES, "code": "TUMOR-VOL",
                                    "display": "Tumor volume (AI)"}]},
               "subject": patient, "basedOn": [sr],
               "derivedFrom": [{"reference": f"ImagingStudy/{study['imagingstudy_id']}"}],
               "effectiveDateTime": iso_now(), 
               "device": {"reference": f"Device/{dev_id}"},
               "valueQuantity": {"value": round(res["volume_ml"], 3), "unit": "mL", "system": UCUM, "code": "mL"}}
        
        obs_id = fhir.create(obs)
        report = {"resourceType": "DiagnosticReport", "status": "preliminary",
                  "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/v2-0074",
                                            "code": "RAD"}]}],
                  "code": {"coding": [{"system": config.LOCAL_CODES, "code": "AI-SEG", "display": "AI tumor segmentation"}]},
                  "subject": patient, "basedOn": [sr], "effectiveDateTime": iso_now(), "issued": iso_now(),
                  "imagingStudy": [{"reference": f"ImagingStudy/{study['imagingstudy_id']}"}],
                  "result": [{"reference": f"Observation/{obs_id}"}],
                  "conclusion": f"Automated tumor volume {res['volume_ml']:.3f} mL ({m['name']} {m['version']}). "
                                "Preliminary, simulation only."}
        dr_id = fhir.create(report)
        prov = {"resourceType": "Provenance",
                "target": [{"reference": f"Observation/{obs_id}"}, {"reference": f"DiagnosticReport/{dr_id}"}],
                "recorded": iso_now(), "agent": [{"who": {"reference": f"Device/{dev_id}"}}]}
        
        data["fhir"] = {"device": dev_id, "observation": obs_id, "report": dr_id, "provenance": fhir.create(prov)}
        _save(job["job_key"], data)

    # step 3: HL7 ORU back to the hospital system
    if not data.get("oru_sent"):
        oru = build_oru(
            order, 
            res["volume_ml"], 
            res["model"], 
            "ORU" + uuid.uuid4().hex[:12])
        
        code, text = ack_result(send_mllp(oru, config.ORU_HOST, config.ORU_PORT))
        
        if code not in ("AA", "CA"):
            raise RuntimeError(f"ORU rejected: {code} {text}")
        
        data["oru_sent"] = True
        _save(job["job_key"], data)


def check_timeouts():
    cutoff = time.time() - config.PENDING_TIMEOUT_S
    for o in db.query(
        "SELECT accession FROM orders WHERE status='pending' AND alerted=0 AND created_at<?", 
        (cutoff,)):
        
        print(f"[ALERT] order {o['accession']} has no study after {config.PENDING_TIMEOUT_S}s")
        db.execute("UPDATE orders SET alerted=1 WHERE accession=?", (o["accession"],))
    
    for s in db.query(
        "SELECT study_uid, accession FROM studies WHERE status='pending' AND alerted=0 AND created_at<?", 
        (cutoff,)):
        
        print(f"[ALERT] study {s['study_uid']} (accession '{s['accession']}') has no order after {config.PENDING_TIMEOUT_S}s")
        db.execute("UPDATE studies SET alerted=1 WHERE study_uid=?", (s["study_uid"],))


def tick():
    for step in (poll_orthanc, reconcile, run_jobs, check_timeouts):
        try:
            step()
        
        except requests.RequestException as e:
            print(f"[worker] {step.__name__}: service unavailable ({e.__class__.__name__}), retrying next tick")
        
        except Exception:
            traceback.print_exc()


def loop():
    while True:
        tick()
        time.sleep(config.POLL_SECONDS)


def notify_his(accession: str, stage: str, study_uid: str = ""):
    """Best-effort progress push to the HIS. A failure here must never stop the pipeline."""
    try:
        requests.post(f"{config.HIS_URL}/internal/order-status",
                      json={"accession": accession, "stage": stage, "study_uid": study_uid or None},
                      timeout=3)
    except requests.RequestException as e:
        print(f"[his] status '{stage}' not delivered ({e.__class__.__name__})")