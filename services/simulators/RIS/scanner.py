import time

import pydicom
from fastapi import HTTPException
from pydicom.uid import generate_uid

from config import NOTIFY, SCAN_SECONDS, SEND_MODE
from database import db
from notifier import notify_medbridge
from orthanc import store_dicom, store_rest
from scan_library import case_files
from utils import now_utc

# --------------------------------
# the "scanner" simulator

def relabel(case: str, examination_details: dict):
    
    # A Study represents the entire imaging examination (e.g., a brain MRI), 
    #   a Series represents a specific group of images within that examination (e.g., T1 or T2 images).

    # Generate deterministic UIDs for this examination
    def uid(*parts):
        return generate_uid(
            # *parts variable number of arguments
            entropy_srcs=[examination_details["accession"], *parts]
        )

    # Find all DICOM files in the selected case
    files = case_files(case)

    if not files:
        raise HTTPException(404, "No DICOM files in case")

    # Prepare the new study information
    now = now_utc()
    study_uid = uid("study")

    # All modified dicom files
    out = []

    # Map the patient's sex to valid DICOM values
    sex = examination_details.get("sex", "")

    if sex not in ("M", "F", "O"):
        sex = ""

    # Process every DICOM instance
    for f in files:

        dicom_file = pydicom.dcmread(f)

        # Check that the selected case matches the requested modality
        # If doctor requestes MRI we should send MRI
        if examination_details.get("modality") and str(dicom_file.get("Modality", "")) != examination_details["modality"]:
            raise HTTPException(400, "Modality mismatch")

        # Patient identity
        dicom_file.PatientID = examination_details.get("patient_id", "")
        dicom_file.PatientName = (
            f'{examination_details.get("family", "")}^{examination_details.get("given", "")}'
        )
        dicom_file.PatientBirthDate = examination_details.get("dob", "")
        dicom_file.PatientSex = sex

        # Examination identity
        dicom_file.AccessionNumber = examination_details["accession"]
        dicom_file.StudyDescription = examination_details.get("exam_text", "")
        dicom_file.RequestedProcedureDescription = examination_details.get("exam_text", "")
        dicom_file.StudyID = examination_details["accession"]

        # Study date and time
        dicom_file.StudyDate = now.strftime("%Y%m%d")
        dicom_file.StudyTime = now.strftime("%H%M%S")

        # Institution
        dicom_file.InstitutionName = "HOSPITAL_SIM"

        # Generate new DICOM UIDs
        dicom_file.StudyInstanceUID = study_uid

        dicom_file.SeriesInstanceUID = uid(
            "series",
            str(dicom_file.get("SeriesInstanceUID", ""))
        )

        dicom_file.SOPInstanceUID = uid(
            "sop",
            str(dicom_file.get("SOPInstanceUID", ""))
        )

        # Update Frame of Reference UID if present
        if "FrameOfReferenceUID" in dicom_file:
            dicom_file.FrameOfReferenceUID = uid(
                "frame",
                str(dicom_file.FrameOfReferenceUID)
            )

        # Keep the file metadata consistent with the dataset
        if getattr(dicom_file, "file_meta", None):
            dicom_file.file_meta.MediaStorageSOPInstanceUID = dicom_file.SOPInstanceUID

        out.append(dicom_file)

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
