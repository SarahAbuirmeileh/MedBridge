"""Alert on orders and studies that never found their counterpart."""

import logging
import time

from medbridge import config
from medbridge.persistence import db

log = logging.getLogger(__name__)


def check_timeouts():
    cutoff = time.time() - config.PENDING_TIMEOUT_S
    for o in db.query("SELECT accession FROM orders WHERE status='pending' AND alerted=0 AND created_at<?", (cutoff,)):
        log.warning(f"[ALERT] order {o['accession']} has no study after {config.PENDING_TIMEOUT_S}s")
        db.execute("UPDATE orders SET alerted=1 WHERE accession=?", (o["accession"],))

    for s in db.query(
        "SELECT study_uid, accession FROM studies WHERE status='pending' AND alerted=0 AND created_at<?", (cutoff,)
    ):
        log.warning(
            f"[ALERT] study {s['study_uid']} (accession '{s['accession']}') has no order after {config.PENDING_TIMEOUT_S}s"
        )
        db.execute("UPDATE studies SET alerted=1 WHERE study_uid=?", (s["study_uid"],))
