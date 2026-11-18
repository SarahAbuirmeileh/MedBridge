import sqlite3

from config import DB_PATH

# ---------- storage ----------

def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute(
        """CREATE TABLE IF NOT EXISTS exams (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            accession TEXT UNIQUE NOT NULL,
            placer TEXT, patient_id TEXT, family TEXT, given TEXT, dob TEXT, sex TEXT,
            exam_code TEXT, exam_text TEXT, modality TEXT, priority TEXT, reason TEXT,
            status TEXT NOT NULL,        -- RECEIVED | ACQUIRING | COMPLETED | FAILED
            error TEXT, scan_case TEXT,
            notify TEXT, notify_error TEXT,   -- NULL | SENT | FAILED
            received TEXT, completed TEXT
        )"""
    )
    return con
