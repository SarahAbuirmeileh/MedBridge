from conftest import ACK_AA, make_orm
from medbridge.hl7 import codec


def test_segments_keeps_first_occurrence_and_splits_fields():
    seg = codec.segments("MSH|^~\\&|A\rOBX|1|first\rOBX|2|second\r")
    assert seg["OBX"][2] == "first"
    assert set(seg) == {"MSH", "OBX"}


def test_f_is_safe_out_of_range():
    assert codec.f(["PID", "1"], 1) == "1"
    assert codec.f(["PID"], 5) == ""
    assert codec.f(None, 1) == ""


def test_comp_takes_first_repetition_and_is_one_based():
    assert codec.comp("P1^^^HOSP~P2^^^X", 1) == "P1"
    assert codec.comp("CODE^Text", 2) == "Text"
    assert codec.comp("CODE", 2) == ""


def test_esc_removes_hl7_delimiters():
    assert codec.esc("a|b^c~d\\e&f\r\ng") == "a b c d e f  g"


def test_control_id_reads_msh10():
    assert codec.control_id(make_orm()) == "CTRL1"


def test_make_ack_replies_to_sender_and_echoes_control_id():
    ack = codec.make_ack(make_orm(), "AE", "bad | text")
    seg = codec.segments(ack)
    assert codec.f(seg["MSH"], 4) == "HIS" and codec.f(seg["MSH"], 5) == "HOSP"
    assert codec.f(seg["MSA"], 1) == "AE" and codec.f(seg["MSA"], 2) == "CTRL1"
    assert codec.f(seg["MSA"], 3) == "bad   text"  # delimiters escaped


def test_ack_result_parses_code_and_text():
    assert codec.ack_result(ACK_AA) == ("AA", "")
    assert codec.ack_result("MSH|^~\\&|A\rMSA|AR|1|nope\r") == ("AR", "nope")


def test_ack_result_without_msa_is_an_error():
    code, text = codec.ack_result("MSH|^~\\&|A|B|C|D|2026||ACK|1|P|2.5\r")
    assert code == "AE" and "no MSA" in text


def test_build_oru_contains_volume_accession_and_model(monkeypatch):
    monkeypatch.setattr(codec, "now_ts", lambda: "20260101120000")
    order = {
        "sender_app": "HIS",
        "sender_fac": "HOSP",
        "placer": "PL1",
        "filler": "FL1",
        "service_code": "MR-BRAIN",
        "service_text": "MR Brain",
        "accession": "ACC001",
        "pid_raw": "PID|1||P123^^^HOSP||DOE^JANE",
    }
    oru = codec.build_oru(order, 12.3456, {"name": "nnunet", "version": "1.0", "kind": "dl"}, "ORU1")
    seg = codec.segments(oru)
    assert codec.f(seg["MSH"], 8) == "ORU^R01^ORU_R01" and codec.f(seg["MSH"], 9) == "ORU1"
    assert codec.f(seg["OBR"], 18) == "ACC001"
    assert codec.f(seg["OBX"], 5) == "12.346"
    assert "nnunet 1.0" in oru and oru.endswith("\r")
