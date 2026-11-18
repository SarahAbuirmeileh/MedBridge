import io

import requests
from pynetdicom import AE

from config import ORTHANC_AET, ORTHANC_DICOM_PORT, ORTHANC_HOST, ORTHANC_REST, RIS_AET

# ---------------------------------------
# Store to Orthanc
# We have 2 moods, according to env var SEND_MODE : rest/dicom

def store_dicom(DICOM_files):
    # Store DICOM into Orthanc using DICOM network communication protocol (C-STORE)
    # AE (Application Entity): Identifies our application in DICOM network communication.
    ae = AE(ae_title=RIS_AET)

    # THese lines stell Orthanc that we want to create a connection
    # That allows us to store CT & MRI
    # CT images
    ae.add_requested_context(
        "1.2.840.10008.5.1.4.1.1.2"
    )
    # MRI images
    ae.add_requested_context(
        "1.2.840.10008.5.1.4.1.1.4"
    )

    # Establish a connection with Orthanc
    assoc = ae.associate(
        ORTHANC_HOST,
        ORTHANC_DICOM_PORT,
        ae_title=ORTHANC_AET
    )

    if not assoc.is_established:
        raise RuntimeError("Could not connect to Orthanc")

    try:
        for DICOM_instance in DICOM_files:
            status = assoc.send_c_store(DICOM_instance)

            if status is None or status.Status != 0x0000:
                raise RuntimeError("DICOM C-STORE failed")

    finally:
        assoc.release()


def store_rest(datasets):
    # Storing DICOM to Orthanc using HTTP (REST API)
    for DICOM_file in datasets:
        
        # Empty buffer to store dicom file
        buf = io.BytesIO()
        # DICOM_file -> is a py obj, we want to convert it into actual dicom representation
        # buf -> is where we want to save the DICOM file
        # write_like_original -> write using pydicom's standard 
        DICOM_file.save_as(buf, write_like_original=False)

        response = requests.post(
            f"{ORTHANC_REST}/instances",
            data=buf.getvalue(),
            timeout=30
        )

        response.raise_for_status()
