import sqlite3
from config import HIS_DB

# --------------------------------------
# Database connection

def db():
    """
    1. open da connection
    2. make sure the orders table exists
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
    
    return con
