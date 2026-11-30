import json
import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from app.settings import Settings
from app.db import Base, User
from app.security import password_hash, RateLimiter, COOKIE

ORIGIN = "https://web-server.lab.test"
SECRET = "unit-test-only-secret-not-for-deployment-123456"
PASSWORD = "Synthetic-test-password!"

@pytest.fixture
def lab(tmp_path):
    path = tmp_path / "auth.json"
    app = create_app(Settings(f"sqlite:///{tmp_path/'test.db'}", SECRET, ORIGIN, str(path)))
    Base.metadata.create_all(app.state.engine)
    with app.state.db.begin() as db:
        db.add(User(username="lab_user", password_hash=password_hash.hash(PASSWORD), active=True))
    # SQLite is used only for HTTP logic tests; real deployment requires PostgreSQL TLS.
    with TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 50001)) as c:
        c.headers.update({"Origin": ORIGIN,"X-Real-IP":"10.10.10.10", "X-Lab-Run-Id":"T-01"})
        yield c, app, path

def login(c, password=PASSWORD, username="lab_user"):
    return c.post("/auth/login", data={"username":username, "password":password})

def events(path):
    return [json.loads(s) for s in path.read_text().splitlines()]

def test_login_logout_and_rotation(lab):
    c, app, path = lab
    assert c.get("/profile").status_code == 401
    res = login(c)
    assert res.status_code == 200
    for flag in ["httponly", "secure", "samesite=strict"]:
        assert flag in res.headers["set-cookie"].lower()
    old = c.cookies.get(COOKIE)
    assert c.get("/profile").status_code == 200
    assert login(c).status_code == 200 and c.cookies.get(COOKIE) != old
    assert c.post("/logout").status_code == 200
    assert c.get("/profile", headers={"cookie":f"{COOKIE}={old}"}).status_code == 401
    assert c.get("/profile").status_code == 401
    assert any(e["event"]["action"] == "user_logout" for e in events(path))
    assert PASSWORD not in path.read_text() and old not in path.read_text()

def test_failures_and_success(lab):
    c, app, path = lab
    for _ in range(5):
        assert login(c, "wrong").status_code == 401
    assert login(c).status_code == 200
    auth = [e for e in events(path) if e["event"]["action"] == "user_login"]
    assert [e["event"]["outcome"] for e in auth] == ["failure"]*5+["success"]
    assert {e["user"]["name"] for e in auth} == {"lab_user"}
    assert {e["source"]["ip"] for e in auth} == {"10.10.10.10"}

def test_invalid_rate_and_unknown_user(lab):
    c, app, path = lab
    assert c.post("/auth/login",data={"username":"lab_user"}).status_code == 422
    a = login(c,"bad", "nobody")
    b = login(c,"bad")
    assert a.status_code == b.status_code == 401 and a.text == b.text
    for _ in range(18):
        assert login(c,"bad").status_code == 401
    assert login(c,"bad").status_code == 429
    assert events(path)[-1]["event"]["reason"] == "rate_limit"
    assert events(path)[-1]["event"]["action"] != "user_login"

def test_rate_window():
    t = [0]
    limiter = RateLimiter(clock=lambda:t[0])
    assert all(limiter.allow("a") for _ in range(20))
    assert not limiter.allow("a") and limiter.allow("b")
    t[0] = 60
    assert limiter.allow("a")

def test_db_unavailable(lab, monkeypatch):
    from sqlalchemy.exc import OperationalError
    c, app, path = lab
    def fail():
        raise OperationalError(None, None, Exception("fake DB failure"))
    monkeypatch.setattr(app.state.db, "begin", fail)
    assert login(c).status_code == 503
    assert events(path)[-1]["event"]["action"] == "service_error"
