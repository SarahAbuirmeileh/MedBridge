import time

import pytest

from medbridge import config
from medbridge.persistence import db

ACK_AA = "MSH|^~\\&|RIS|FAC|MEDBRIDGE|MEDBRIDGE|20260101120000||ACK|X1|P|2.5\rMSA|AA|CTRL1\r"


def make_orm(control="NW", accession="ACC001", pid="P123", msg_type="ORM^O01^ORM_O01") -> str:
    obr = ["OBR"] + [""] * 25
    obr[1], obr[2], obr[3], obr[4], obr[18] = "1", "PL1", "FL1", "MR-BRAIN^MR Brain", accession
    return (
        "\r".join(
            [
                f"MSH|^~\\&|HIS|HOSP|MEDBRIDGE|MEDBRIDGE|20260101120000||{msg_type}|CTRL1|P|2.5",
                f"PID|1||{pid}^^^HOSP||DOE^JANE",
                f"ORC|{control}|PL1|FL1||CM",
                "|".join(obr),
            ]
        )
        + "\r"
    )


@pytest.fixture
def tmpdb(tmp_path, monkeypatch):
    """A fresh SQLite file per test."""
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    db.init()
    return db


@pytest.fixture
def order_row(tmpdb):
    def _insert(accession="ACC001", pid="P123", status="pending"):
        tmpdb.execute(
            "INSERT INTO orders(accession,pid_value,patient_ref,servicerequest_id,placer,filler,service_code,"
            "service_text,pid_raw,sender_app,sender_fac,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                accession,
                pid,
                "pat1",
                "sr1",
                "PL1",
                "FL1",
                "MR-BRAIN",
                "MR Brain",
                f"PID|1||{pid}^^^HOSP||DOE^JANE",
                "HIS",
                "HOSP",
                status,
                time.time(),
            ),
        )

    return _insert


@pytest.fixture
def study_row(tmpdb):
    def _insert(uid="1.2.3", accession="ACC001", pid="P123", status="pending", imagingstudy_id=None):
        tmpdb.execute(
            "INSERT INTO studies(study_uid,orthanc_id,accession,pid_value,status,imagingstudy_id,created_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (uid, "orth-1", accession, pid, status, imagingstudy_id, time.time()),
        )

    return _insert
