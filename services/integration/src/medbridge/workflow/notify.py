"""Best-effort progress notifications to the HIS."""

import logging

import requests

from medbridge import config

log = logging.getLogger(__name__)


def notify_his(accession: str, stage: str, study_uid: str = ""):
    """Best-effort progress push to the HIS. A failure here must never stop the pipeline."""
    try:
        requests.post(
            f"{config.HIS_URL}/internal/order-status",
            json={"accession": accession, "stage": stage, "study_uid": study_uid or None},
            timeout=3,
        )
    except requests.RequestException as e:
        log.warning(f"[his] status '{stage}' not delivered ({e.__class__.__name__})")
