"""Step 2: match pending studies with orders, create the ImagingStudy and queue the AI job."""

import logging
import time

import requests

from medbridge import config
from medbridge.clients import fhir, orthanc
from medbridge.clients import inference as ai
from medbridge.persistence import db
from medbridge.workflow.notify import notify_his

log = logging.getLogger(__name__)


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
            log.warning(
                f"[ALERT] accession {study['accession']}: order patient '{order['pid_value']}' != "
                f"DICOM PatientID '{study['pid_value']}'. Study blocked (STRICT_PATIENT_CHECK)."
            )
            db.execute("UPDATE studies SET status='mismatch' WHERE study_uid=?", (study["study_uid"],))
            continue

        # Check id the AI model is alive
        try:
            model = ai.health()
        except requests.RequestException:
            return  # AI service down: try again next tick

        # Create an ImagingStudy resource in FHIR
        st = orthanc.study(study["orthanc_id"])
        imaging = {
            "resourceType": "ImagingStudy",
            "status": "available",
            "identifier": [{"system": config.DICOM_UID_SYSTEM, "value": f"urn:oid:{study['study_uid']}"}],
            "subject": {"reference": f"Patient/{order['patient_ref']}"},
            "basedOn": [{"reference": f"ServiceRequest/{order['servicerequest_id']}"}],
            "numberOfSeries": len(st.get("Series", [])),
            "numberOfInstances": orthanc.instance_count(study["orthanc_id"]),
        }

        iid = fhir.find_or_create(imaging, config.DICOM_UID_SYSTEM, f"urn:oid:{study['study_uid']}")
        key = f"{study['study_uid']}|{model['model']}|{model['version']}"

        db.execute(
            "UPDATE studies SET status='matched', imagingstudy_id=? WHERE study_uid=?", (iid, study["study_uid"])
        )
        db.execute("UPDATE orders SET status='matched' WHERE accession=?", (study["accession"],))
        db.execute(
            "INSERT OR IGNORE INTO jobs(job_key,study_uid,accession,created_at) VALUES(?,?,?,?)",
            (key, study["study_uid"], study["accession"], time.time()),
        )

        log.info(f"[match] accession {study['accession']} -> ImagingStudy/{iid}, job {key}")
        notify_his(study["accession"], "SCANNED", study["study_uid"])
