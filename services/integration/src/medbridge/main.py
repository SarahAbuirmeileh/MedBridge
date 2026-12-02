"""MedBridge integration service entry point.  Run: ``python -m medbridge``

MLLP :MLLP_PORT   HL7 listener for HIS/RIS (ORM/ORU), plus the background workflow loop.
The AI model is a separate HTTP service (INFERENCE_URL).
"""

import logging
import os
import threading

from medbridge import config, orders, workflow
from medbridge.hl7 import MLLPServer
from medbridge.persistence import db

log = logging.getLogger("medbridge")


def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    db.init()
    threading.Thread(target=workflow.loop, daemon=True, name="worker").start()

    srv = MLLPServer(("0.0.0.0", config.MLLP_PORT), orders.handle_message)
    log.info(
        "MedBridge on MLLP %s; RIS %s:%s; ORU to %s:%s",
        config.MLLP_PORT,
        config.RIS_HOST,
        config.RIS_PORT,
        config.ORU_HOST,
        config.ORU_PORT,
    )
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        log.info("shutting down")
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
