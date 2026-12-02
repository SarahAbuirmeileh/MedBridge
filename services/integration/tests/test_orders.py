import pytest
import requests

from conftest import ACK_AA, make_orm
from medbridge import orders
from medbridge.hl7 import ack_result


@pytest.fixture
def fakes(tmpdb, monkeypatch):
    """Fake FHIR and RIS; record how often each is called."""
    calls = {"fhir": 0, "ris": 0}

    def find_or_create(*a, **k):
        calls["fhir"] += 1
        return "sr1"

    def ris(msg, host, port):
        calls["ris"] += 1
        return ACK_AA

    monkeypatch.setattr(orders.fhir, "resolve_patient", lambda pid: "pat1")
    monkeypatch.setattr(orders.fhir, "find_or_create", find_or_create)
    monkeypatch.setattr(orders, "send_mllp", ris)
    return calls


def code(ack):
    return ack_result(ack)[0]


def test_unsupported_message_type_is_rejected(fakes):
    assert code(orders.handle_message(make_orm(msg_type="ADT^A01"))) == "AR"


def test_order_without_accession_is_an_error(fakes):
    assert code(orders.handle_message(make_orm(accession=""))) == "AE"


def test_new_order_is_stored_forwarded_and_acked(fakes, tmpdb):
    assert code(orders.handle_message(make_orm())) == "AA"
    row = tmpdb.query("SELECT * FROM orders")[0]
    assert (row["accession"], row["forwarded"], row["servicerequest_id"]) == ("ACC001", 1, "sr1")
    assert fakes == {"fhir": 1, "ris": 1}


def test_duplicate_order_is_idempotent(fakes, tmpdb):
    orders.handle_message(make_orm())
    ack = orders.handle_message(make_orm())
    assert code(ack) == "AA" and "duplicate" in ack_result(ack)[1]
    assert len(tmpdb.query("SELECT * FROM orders")) == 1
    assert fakes == {"fhir": 1, "ris": 1}  # nothing re-sent


def test_ris_down_gives_ae_then_retry_succeeds_without_duplicates(fakes, tmpdb, monkeypatch):
    def down(*a, **k):
        raise ConnectionRefusedError()

    monkeypatch.setattr(orders, "send_mllp", down)
    assert code(orders.handle_message(make_orm())) == "AE"
    assert tmpdb.query("SELECT forwarded FROM orders")[0]["forwarded"] == 0

    monkeypatch.setattr(orders, "send_mllp", lambda *a, **k: ACK_AA)
    assert code(orders.handle_message(make_orm())) == "AA"
    assert len(tmpdb.query("SELECT * FROM orders")) == 1
    assert tmpdb.query("SELECT forwarded FROM orders")[0]["forwarded"] == 1


def test_unknown_patient_is_rejected_with_ae(fakes, monkeypatch):
    def missing(pid):
        raise orders.fhir.PatientNotFound(f"patient {pid} not found")

    monkeypatch.setattr(orders.fhir, "resolve_patient", missing)
    assert code(orders.handle_message(make_orm())) == "AE"


def test_fhir_outage_is_a_retryable_ae(fakes, monkeypatch):
    def boom(pid):
        raise requests.ConnectionError()

    monkeypatch.setattr(orders.fhir, "resolve_patient", boom)
    ack = orders.handle_message(make_orm())
    assert "retry" in ack_result(ack)[1] and code(ack) == "AE"


def test_status_change_updates_exam_status(fakes, tmpdb):
    orders.handle_message(make_orm())
    assert code(orders.handle_message(make_orm(control="SC"))) == "AA"
    assert tmpdb.query("SELECT exam_status FROM orders")[0]["exam_status"] == "CM"  # ORC-5
