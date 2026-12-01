# client for the AI inference service.
# inference service is a separate application
# (server) that runs a trained AI model to make predictions on new data.
import requests
import config


class PermanentError(Exception):
    """Retrying will not help (bad input)."""


def health() -> dict:
    # Checks whether the inference service is running and responding.
    r = requests.get(f"{config.INFERENCE_URL}/health", timeout=5)
    r.raise_for_status()
    return r.json()


def segment(zip_bytes: bytes) -> dict:
    r = requests.post(
        f"{config.INFERENCE_URL}/v1/segment",
        files={
            "study": ("study.zip", zip_bytes, "application/zip")
            },
        timeout=600)
    
    if r.status_code == 422:
        raise PermanentError(r.json().get("detail", "inference rejected the study"))
    r.raise_for_status()
    return r.json()
