from fastapi.testclient import TestClient
from w1_first_api.app import app

client = TestClient(app)

def test_ping():
    r = client.get("/ping")
    assert r.status_code == 200
    assert r.json() == {"pong": True}
