import pytest

from app import create_app


@pytest.fixture()
def client():
    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.get_json() == {"status": "ok"}


def test_create_and_get(client):
    resp = client.post("/items", json={"name": "pen", "price": 1.5})
    assert resp.status_code == 201
    item = resp.get_json()
    assert item == {"id": 1, "name": "pen", "price": 1.5}
    resp = client.get("/items/1")
    assert resp.status_code == 200
    assert resp.get_json()["name"] == "pen"


def test_list(client):
    client.post("/items", json={"name": "a"})
    client.post("/items", json={"name": "b", "price": 2})
    resp = client.get("/items")
    assert resp.status_code == 200
    assert [i["name"] for i in resp.get_json()] == ["a", "b"]


def test_create_invalid(client):
    resp = client.post("/items", json={"price": 3})
    assert resp.status_code == 400
    assert resp.get_json() == {"error": "name is required"}
    resp = client.post("/items", json={"name": "x", "price": -1})
    assert resp.status_code == 400


def test_update(client):
    client.post("/items", json={"name": "pen", "price": 1})
    resp = client.put("/items/1", json={"price": 2})
    assert resp.status_code == 200
    assert resp.get_json() == {"id": 1, "name": "pen", "price": 2.0}
    assert client.put("/items/99", json={"price": 2}).status_code == 404


def test_delete(client):
    client.post("/items", json={"name": "pen"})
    resp = client.delete("/items/1")
    assert resp.status_code == 204
    assert client.get("/items/1").status_code == 404


def test_get_missing(client):
    resp = client.get("/items/42")
    assert resp.status_code == 404
    assert resp.get_json() == {"error": "not found"}
