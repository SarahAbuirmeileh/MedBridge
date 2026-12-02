"""Step 1: detect new studies in Orthanc and register them."""

import logging
import time

from medbridge.clients import orthanc
from medbridge.persistence import db

log = logging.getLogger(__name__)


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
        "INSERT OR IGNORE INTO studies(study_uid,orthanc_id,accession,pid_value,status,created_at) VALUES(?,?,?,?,?,?)",
        (uid, orthanc_id, accession, ptags.get("PatientID", ""), status, time.time()),
    )
    if n:
        log.info(f"[study] {uid} accession '{accession}' -> {status}")
