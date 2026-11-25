import time

import pydicom
from fastapi import HTTPException
from pydicom.uid import generate_uid

from config import NOTIFY, SCAN_SECONDS, SEND_MODE
from database import db
from notifier import notify_medbridge
from orthanc import store_dicom, store_rest
from scan_library import case_series
from utils import now_utc

# --------------------------------
# the "scanner" simulator

def relabel(case: str, examination_details: dict):
    accession = examination_details["accession"]

    def uid(*parts):
        # joined into one string so ("a","bc") and ("ab","c") can never give the same UID
        return generate_uid(entropy_srcs=["|".join([accession, *parts])])

    series_map = case_series(case)
    if not series_map:
        raise HTTPException(404, "No DICOM files in case")

    now = now_utc()
    study_uid = uid("study")
    frame_uid = uid("frame")   # one shared frame of reference (see note 2)

    sex = examination_details.get("sex", "")
    if sex not in ("M", "F", "O"):
        sex = ""

    out = []
    for series_number, (series_name, files) in enumerate(series_map.items(), start=1):
        series_uid = uid("series", series_name)

        for f in files:
            ds = pydicom.dcmread(f)

            if examination_details.get("modality") and str(ds.get("Modality", "")) != examination_details["modality"]:
                raise HTTPException(400, f"Modality mismatch in series {series_name}")

            # Patient identity
            ds.PatientID = examination_details.get("patient_id", "")
            ds.PatientName = f'{examination_details.get("family", "")}^{examination_details.get("given", "")}'
            ds.PatientBirthDate = examination_details.get("dob", "")
            ds.PatientSex = sex

            # Examination identity (identical in all series)
            ds.AccessionNumber = accession
            ds.StudyID = accession
            ds.StudyDescription = examination_details.get("exam_text", "")
            ds.RequestedProcedureDescription = examination_details.get("exam_text", "")
            ds.StudyDate = now.strftime("%Y%m%d")
            ds.StudyTime = now.strftime("%H%M%S")
            ds.InstitutionName = "HOSPITAL_SIM"

            # Study / series / instance identity
            ds.StudyInstanceUID = study_uid
            ds.SeriesInstanceUID = series_uid
            ds.SeriesDescription = series_name
            ds.SeriesNumber = series_number
            ds.SOPInstanceUID = uid("sop", series_name, f.name, str(ds.get("SOPInstanceUID", "")))

            if "FrameOfReferenceUID" in ds:
                ds.FrameOfReferenceUID = frame_uid

            if getattr(ds, "file_meta", None):
                ds.file_meta.MediaStorageSOPInstanceUID = ds.SOPInstanceUID

            out.append(ds)

    return out, study_uid


def acquire(exam_id: int, case: str):
    con = db()

    examination = dict(
        con.execute(
            "SELECT * FROM exams WHERE id=?",
            (exam_id,)
        ).fetchone()
    )

    try:
        time.sleep(SCAN_SECONDS)

        dataset, _ = relabel(case, examination)

        (store_rest if SEND_MODE == "rest" else store_dicom)(dataset)

        con.execute(
            "UPDATE exams SET status='COMPLETED', error=NULL, completed=? WHERE id=?",
            (now_utc().isoformat(), exam_id)
        )

        con.commit()

    except Exception as e:  # noqa: BLE001 - surfaced in the UI
        con.execute(
            "UPDATE exams SET status='FAILED', error=? WHERE id=?",
            (str(e)[:300], exam_id)
        )

        con.commit()
        return

    if NOTIFY:
        notify_medbridge(exam_id)
