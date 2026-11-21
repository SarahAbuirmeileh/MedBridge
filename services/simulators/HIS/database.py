import sqlite3
from datetime import datetime, timezone
from config import HIS_DB

# --------------------------------------
# Database connection

# Order of the progress stages the doctor sees; a stage can only move forward
STAGE_RANK = {"ORDERED": 0, "SCANNED": 1, "AI_RUNNING": 2, "READY": 3}

# Columns added after the first version of the table
# (CREATE TABLE IF NOT EXISTS does not change a table that already exists)
EXTRA_COLUMNS = {
    "stage": "TEXT",
    "study_uid": "TEXT",
    "result_volume_ml": "REAL",
    "stage_updated": "TEXT",
}

def db():
    """
    1. open da connection
    2. make sure the orders table exists (and has the progress columns)
    3. make us access values using column names
    4. return the connection
    """
    con=sqlite3.connect(HIS_DB)
    con.row_factory = sqlite3.Row # access values using column names e.g., raw["patient_id"]
    
    # make sure the orders table exists
    con.execute(
        """CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            accession TEXT UNIQUE,
            patient_id TEXT NOT NULL,
            patient_name TEXT NOT NULL,
            exam_code TEXT NOT NULL,
            exam_text TEXT NOT NULL,
            priority TEXT NOT NULL,
            reason TEXT,
            status TEXT NOT NULL,          -- CREATED | QUEUED | ACCEPTED | REJECTED
            last_error TEXT,
            created TEXT NOT NULL,
            hl7 TEXT
        )"""
    )

    # add the progress columns to an existing table if they are missing
    have = {r["name"] for r in con.execute("PRAGMA table_info(orders)")}
    for name, typ in EXTRA_COLUMNS.items():
        if name not in have:
            try:
                con.execute(f"ALTER TABLE orders ADD COLUMN {name} {typ}")
            except sqlite3.OperationalError:
                pass # another thread added it first
    con.commit()
    
    return con


def set_stage(accession: str, stage: str, study_uid: str | None = None, volume_ml: float | None = None) -> bool:
    """Move an order to a later stage. Returns False if the accession is unknown.
    Used by the status endpoint (SCANNED / AI_RUNNING) and by the ORU handler (READY)."""
    con = db()
    try:
        row = con.execute("SELECT stage FROM orders WHERE accession=?", (accession,)).fetchone()
        if row is None:
            return False
        # ignore late or duplicate updates that would move the stage backwards
        if STAGE_RANK.get(row["stage"] or "ORDERED", 0) <= STAGE_RANK[stage]:
            con.execute(
                "UPDATE orders SET stage=?, stage_updated=?, "
                "study_uid=COALESCE(?, study_uid), result_volume_ml=COALESCE(?, result_volume_ml) "
                "WHERE accession=?",
                (stage, datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 study_uid or None, volume_ml, accession))
            con.commit()
        return True
    finally:
        con.close()