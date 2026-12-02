import json
import time

import pytest
import requests

from conftest import ACK_AA
from medbridge import config
from medbridge.workflow import jobs
from medbridge.workflow import reconcile as rec

MODEL = {"model": "nnunet", "version": "1.0"}
AI_RESULT = {
    "model": {"name": "nnunet", "version": "1.0", "kind": "dl"},
    "volume_ml": 12.3456,
    "voxel_count": 100,
    "warnings": [],
    "seg_sop_instance_uid": "9.9.9",
    "seg_dicom_base64": None,
}


class Spy:
    """Counts calls to each fake collaborator."""

    def __init__(self):
        self.n = {"health": 0, "segment": 0, "fhir_create": 0, "oru": 0, "notify": []}


@pytest.fixture
def spy(monkeypatch):
    s = Spy()

    def health():
        s.n["health"] += 1
        return dict(MODEL)

    def segment(zip_bytes):
        s.n["segment"] += 1
        return dict(AI_RESULT)

    def fhir_create(resource):
        s.n["fhir_create"] += 1
        return f"{resource['resourceType']}-{s.n['fhir_create']}"

    for mod in (rec, jobs):
        monkeypatch.setattr(mod, "notify_his", lambda acc, stage, uid="": s.n["notify"].append(stage))
    monkeypatch.setattr(rec.ai, "health", health)
    monkeypatch.setattr(jobs.ai, "segment", segment)
    monkeypatch.setattr(rec.orthanc, "study", lambda oid: {"Series": ["s1", "s2"]})
    monkeypatch.setattr(rec.orthanc, "instance_count", lambda oid: 120)
    monkeypatch.setattr(jobs.orthanc, "archive", lambda oid: b"zip")
    monkeypatch.setattr(rec.fhir, "find_or_create", lambda *a, **k: "IS1")
    monkeypatch.setattr(jobs.fhir, "find_or_create", lambda *a, **k: "Device1")
    monkeypatch.setattr(jobs.fhir, "create", fhir_create)

    def oru(msg, host, port):
        s.n["oru"] += 1
        return ACK_AA

    monkeypatch.setattr(jobs, "send_mllp", oru)
    return s


# ------------------------------------------------------------------ reconcile
def test_matching_creates_job_keyed_by_study_model_and_version(tmpdb, order_row, study_row, spy):
    order_row(), study_row()
    rec.reconcile()
    assert tmpdb.query("SELECT status FROM studies")[0]["status"] == "matched"
    assert tmpdb.query("SELECT status FROM orders")[0]["status"] == "matched"
    assert [j["job_key"] for j in tmpdb.query("SELECT * FROM jobs")] == ["1.2.3|nnunet|1.0"]
    assert spy.n["notify"] == ["SCANNED"]


def test_reconcile_twice_does_not_duplicate_the_job(tmpdb, order_row, study_row, spy):
    order_row(), study_row()
    rec.reconcile()
    rec.reconcile()
    assert len(tmpdb.query("SELECT * FROM jobs")) == 1


def test_scan_before_order_matches_once_the_order_arrives(tmpdb, order_row, study_row, spy):
    study_row()
    rec.reconcile()
    assert tmpdb.query("SELECT status FROM studies")[0]["status"] == "pending"
    order_row()
    rec.reconcile()
    assert tmpdb.query("SELECT status FROM studies")[0]["status"] == "matched"


def test_patient_mismatch_blocks_study_when_strict(tmpdb, order_row, study_row, spy, monkeypatch):
    monkeypatch.setattr(config, "STRICT_PATIENT_CHECK", True)
    order_row(pid="P123"), study_row(pid="OTHER")
    rec.reconcile()
    assert tmpdb.query("SELECT status FROM studies")[0]["status"] == "mismatch"
    assert tmpdb.query("SELECT * FROM jobs") == []


def test_inference_down_leaves_study_pending_for_next_tick(tmpdb, order_row, study_row, spy, monkeypatch):
    def down():
        raise requests.ConnectionError()

    monkeypatch.setattr(rec.ai, "health", down)
    order_row(), study_row()
    rec.reconcile()
    assert tmpdb.query("SELECT status FROM studies")[0]["status"] == "pending"


@pytest.mark.xfail(
    strict=True,
    reason="README claims a model-version bump re-processes studies once, but "
    "reconcile() only looks at status='pending' studies, so a matched "
    "study is never re-queued. Decide: fix the code or the README.",
)
def test_model_version_bump_queues_a_new_job(tmpdb, order_row, study_row, spy, monkeypatch):
    order_row(), study_row()
    rec.reconcile()
    monkeypatch.setattr(rec.ai, "health", lambda: {"model": "nnunet", "version": "2.0"})
    rec.reconcile()
    assert len(tmpdb.query("SELECT * FROM jobs")) == 2


# ------------------------------------------------------------------ jobs
@pytest.fixture
def queued_job(tmpdb, order_row, study_row):
    order_row(), study_row(imagingstudy_id="IS1")
    tmpdb.execute(
        "INSERT INTO jobs(job_key,study_uid,accession,created_at) VALUES(?,?,?,?)",
        ("1.2.3|nnunet|1.0", "1.2.3", "ACC001", time.time()),
    )


def job(tmpdb):
    return tmpdb.query("SELECT * FROM jobs")[0]


def test_job_runs_all_three_steps_once(tmpdb, queued_job, spy):
    jobs.run_jobs()
    j = job(tmpdb)
    data = json.loads(j["data"])
    assert j["status"] == "done"
    assert set(data) == {"ai", "fhir", "oru_sent"}
    assert (spy.n["segment"], spy.n["fhir_create"], spy.n["oru"]) == (1, 3, 1)
    assert spy.n["notify"] == ["AI_RUNNING"]


def test_retry_resumes_after_the_failed_step_without_repeating_earlier_ones(tmpdb, queued_job, spy, monkeypatch):
    monkeypatch.setattr(jobs, "send_mllp", lambda *a, **k: (_ for _ in ()).throw(ConnectionRefusedError()))
    jobs.run_jobs()
    j = job(tmpdb)
    assert (j["status"], j["attempts"]) == ("queued", 1)
    assert j["next_try"] > time.time()  # backoff
    assert set(json.loads(j["data"])) == {"ai", "fhir"}  # progress was saved

    monkeypatch.setattr(jobs, "send_mllp", lambda *a, **k: ACK_AA)
    tmpdb.execute("UPDATE jobs SET next_try=0")
    jobs.run_jobs()
    assert job(tmpdb)["status"] == "done"
    assert spy.n["segment"] == 1 and spy.n["fhir_create"] == 3  # AI and FHIR were NOT redone


def test_permanent_inference_error_goes_straight_to_dead_letter(tmpdb, queued_job, spy, monkeypatch):
    def reject(zip_bytes):
        raise jobs.ai.PermanentError("not a 3D series")

    monkeypatch.setattr(jobs.ai, "segment", reject)
    jobs.run_jobs()
    j = job(tmpdb)
    assert (j["status"], j["attempts"]) == ("dead", 1) and "3D series" in j["last_error"]


def test_transient_errors_dead_letter_after_max_attempts(tmpdb, queued_job, spy, monkeypatch):
    monkeypatch.setattr(config, "MAX_ATTEMPTS", 2)
    monkeypatch.setattr(jobs, "send_mllp", lambda *a, **k: "MSH|^~\\&|A\rMSA|AE|1|boom\r")
    for _ in range(2):
        tmpdb.execute("UPDATE jobs SET next_try=0")
        jobs.run_jobs()
    j = job(tmpdb)
    assert (j["status"], j["attempts"]) == ("dead", 2) and "ORU rejected" in j["last_error"]


def test_backoff_is_capped_at_five_minutes(tmpdb, queued_job):
    j = dict(job(tmpdb), attempts=20)
    jobs._fail(j, "x", dead=False)
    assert job(tmpdb)["next_try"] - time.time() <= 300.5
