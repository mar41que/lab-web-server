import json
from types import SimpleNamespace
from app.events import context, emit, make_logger

def request(peer, headers):
    r = SimpleNamespace(client=SimpleNamespace(host=peer), headers=headers, method="POST", url=SimpleNamespace(path="/auth/login"), state=SimpleNamespace())
    r.state.lab_context = context(r)
    return r

def test_proxy_boundary():
    h = {"x-real-ip":"10.10.10.10", "x-request-id":"a"*32, "x-lab-run-id":"T-03"}
    assert context(request("127.0.0.1", h)) == ("10.10.10.10", "a"*32, "T-03")
    ip, trace, run = context(request("10.10.20.2", h))
    assert ip == "10.10.20.2" and trace != "a"*32 and run is None

def test_event_schema(tmp_path):
    path = tmp_path / "auth.json"
    logger = make_logger(path)
    r = request("127.0.0.1", {"x-real-ip":"10.10.10.10", "x-lab-run-id":"T-03"})
    emit(logger,r,"user_login","failure",401,"lab_user","invalid_credentials")
    e = json.loads(path.read_text())
    assert e["source"]["ip"] == "10.10.10.10"
    assert e["event"]["outcome"] == "failure" and e["event"]["category"] == ["authentication"]
    assert e["http"]["response"]["status_code"] == 401
    assert e["@timestamp"].endswith("Z") and e["lab"]["run_id"] == "T-03"
    assert "password" not in e and "cookie" not in e
