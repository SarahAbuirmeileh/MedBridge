import requests
import config

T = 30


def _get(path, **kw):
    # handles GET requests to Orthanc
    r = requests.get(
        f"{config.ORTHANC_URL}{path}",
        auth=config.ORTHANC_AUTH, 
        timeout=T, 
        **kw # allows additional request parameters to be passed
        )
    r.raise_for_status()
    return r


def changes(since: int, limit: int = 100) -> dict:
    # Monitor changes in Orthanc
    return _get(
            "/changes", 
            params={"since": since, "limit": limit} # limit: Max number of changes to retrieve
        ).json()


def study(orthanc_id: str) -> dict:
    # Retrieve study information
    return _get(f"/studies/{orthanc_id}").json()


def instance_count(orthanc_id: str) -> int:
    # Count DICOM instances in a study (a study has many series)
    return len(_get(f"/studies/{orthanc_id}/instances").json())


def archive(orthanc_id: str) -> bytes:
    """Download the whole study as a zip, ready to hand to the inference service."""
    return _get(f"/studies/{orthanc_id}/archive").content


def store(dicom_bytes: bytes) -> dict:
    # Upload a DICOM file to Orthanc
    r = requests.post(
            f"{config.ORTHANC_URL}/instances", 
            data=dicom_bytes, 
            auth=config.ORTHANC_AUTH,
            headers={"Content-Type": "application/dicom"}, 
            timeout=T
        )
    r.raise_for_status()
    return r.json()
