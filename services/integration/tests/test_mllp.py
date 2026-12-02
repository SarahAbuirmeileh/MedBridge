import threading

import pytest

from conftest import make_orm
from medbridge.hl7 import MLLPServer, ack_result, make_ack, send_mllp


@pytest.fixture
def server():
    srv = MLLPServer(("127.0.0.1", 0), lambda msg: make_ack(msg, "AA", "got it"))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def test_round_trip_over_a_real_socket(server):
    reply = send_mllp(make_orm(), "127.0.0.1", server.server_address[1])
    assert ack_result(reply) == ("AA", "got it")


def test_unreachable_host_raises_oserror():
    with pytest.raises(OSError):
        send_mllp(make_orm(), "127.0.0.1", 1, timeout=0.5)
