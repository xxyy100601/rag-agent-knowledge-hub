"""W1 验收测试：不要改这个文件，让它一条一条变绿就行。"""

import pytest
from fastapi.testclient import TestClient

from w1_first_api import app as app_module
from w1_first_api.app import app

client = TestClient(app)


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_create_note_returns_201_and_body():
    r = client.post("/notes", json={"title": "第一条", "content": "hello"})
    assert r.status_code == 201
    body = r.json()
    assert body["title"] == "第一条"
    assert body["content"] == "hello"
    assert isinstance(body["id"], int)


def test_create_note_rejects_empty_title():
    r = client.post("/notes", json={"title": "", "content": "x"})
    assert r.status_code == 422


def test_list_notes_contains_created():
    client.post("/notes", json={"title": "被列出来", "content": "..."})
    r = client.get("/notes")
    assert r.status_code == 200
    assert any(n["title"] == "被列出来" for n in r.json())


def test_store_comes_from_dependency():
    get_store = getattr(app_module, "get_store", None)
    if get_store is None:
        pytest.fail("app.py 里还没有定义 get_store()")
    store = []
    app.dependency_overrides[get_store] = lambda: store
    try:
        client.post("/notes", json={"title": "t", "content": "c"})
        assert len(store) == 1
    finally:
        app.dependency_overrides.clear()
