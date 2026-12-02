"""SQLite state (stand-in for the PostgreSQL in the plan). One short-lived connection per call, one lock."""

import sqlite3
import threading
from contextlib import contextmanager

from medbridge import config

_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders(
  accession TEXT PRIMARY KEY, 
  pid_value TEXT, 
  patient_ref TEXT, 
  servicerequest_id TEXT,
  placer TEXT, 
  filler TEXT, 
  service_code TEXT, 
  service_text TEXT, 
  pid_raw TEXT,
  sender_app TEXT, 
  sender_fac TEXT,
  status TEXT DEFAULT 'pending',      -- pending | matched
  exam_status TEXT DEFAULT '',        -- last ORC-5 seen in an SC message
  forwarded INTEGER DEFAULT 0, 
  alerted INTEGER DEFAULT 0, 
  created_at REAL);
  
CREATE TABLE IF NOT EXISTS studies(
  study_uid TEXT PRIMARY KEY, 
  orthanc_id TEXT, 
  accession TEXT, 
  pid_value TEXT,
  status TEXT DEFAULT 'pending',      -- pending | matched | mismatch | ignored
  imagingstudy_id TEXT, 
  alerted INTEGER DEFAULT 0, 
  created_at REAL
  );
  
CREATE TABLE IF NOT EXISTS jobs(
  job_key TEXT PRIMARY KEY, 
  study_uid TEXT, 
  accession TEXT,
  status TEXT DEFAULT 'queued',       -- queued | done | dead
  attempts INTEGER DEFAULT 0, 
  next_try REAL DEFAULT 0, 
  last_error TEXT DEFAULT '',
  data TEXT DEFAULT '{}',
  created_at REAL
  );
  
CREATE TABLE IF NOT EXISTS kv(
    key TEXT PRIMARY KEY, 
    value TEXT
    );
"""


@contextmanager
def _conn():
    # we have multi-thread each for it's usage:
    # receive HL7, receive DICOM study from orthanc
    with _lock:
        # So put a lock to prevent threads from accessing the DB at the same time
        c = sqlite3.connect(config.DB_PATH, timeout=30)
        c.row_factory = sqlite3.Row
        try:
            yield c
            # Allow to perform SQL quires and then commit the changes to the database
            c.commit()
        finally:
            c.close()


def init():
    with _conn() as c:
        c.executescript(SCHEMA)


def query(sql, args=()):
    # To get data
    with _conn() as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]


def execute(sql, args=()):
    # To modify data
    with _conn() as c:
        # Return the # of raws affected by the operation (INSERT, UPDATE, DELETE)
        return c.execute(sql, args).rowcount


def kv_get(key, default=None):
    rows = query("SELECT value FROM kv WHERE key=?", (key,))
    return rows[0]["value"] if rows else default


def kv_set(key, value):
    execute(
        "INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value))
    )
