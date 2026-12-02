"""The worker loop: poll Orthanc, reconcile, run jobs, check timeouts."""

import logging
import time

import requests

from medbridge import config
from medbridge.workflow.jobs import run_jobs
from medbridge.workflow.poller import poll_orthanc
from medbridge.workflow.reconcile import reconcile
from medbridge.workflow.timeouts import check_timeouts

log = logging.getLogger(__name__)


def tick():
    for step in (poll_orthanc, reconcile, run_jobs, check_timeouts):
        try:
            step()

        except requests.RequestException as e:
            log.warning(f"[worker] {step.__name__}: service unavailable ({e.__class__.__name__}), retrying next tick")

        except Exception:
            log.exception("[worker] %s crashed", step.__name__)


def loop():
    while True:
        tick()
        time.sleep(config.POLL_SECONDS)
