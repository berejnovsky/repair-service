import sys
from pathlib import Path
sys.path.append(str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_create_request():
    r = client.post(
        "/requests",
        data={
            "client_name": "Test",
            "phone": "1",
            "address": "A",
            "problem_text": "P",
        },
        follow_redirects=False,
    )
    assert r.status_code == 302


def test_take_conflict():
    login_page = client.get("/login")
    assert login_page.status_code == 200

    login = client.post("/login", data={"user_id": 2}, follow_redirects=False)
    assert login.status_code == 302

    first = client.post("/master/4/take", follow_redirects=False)
    second = client.post("/master/4/take", follow_redirects=False)

    assert first.status_code in (302, 409)
    assert second.status_code in (302, 409)
    assert second.status_code == 409
