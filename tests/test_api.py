import psycopg
import pytest
from fastapi.testclient import TestClient

import example.app as example
from tenant_rls import keys


@pytest.fixture
def client(db_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", db_url)
    return TestClient(example.app)


def test_missing_or_unknown_key_is_401(client):
    assert client.get("/notes").status_code == 401
    assert client.get("/notes", headers={"x-api-key": "nope"}).status_code == 401


def test_key_decides_the_tenant(client):
    r = client.get("/notes", headers={"x-api-key": "key-acme"})
    assert r.status_code == 200
    seen = [n["body"] for n in r.json()]
    assert "acme secret" in seen and "globex secret" not in seen


def test_tenant_in_the_body_is_ignored(client):
    r = client.post("/notes", json={"body": "hello", "tenant_id": "globex"}, headers={"x-api-key": "key-acme"})
    assert r.status_code == 201
    globex = client.get("/notes", headers={"x-api-key": "key-globex"}).json()
    assert "hello" not in [n["body"] for n in globex]
    acme = client.get("/notes", headers={"x-api-key": "key-acme"}).json()
    assert "hello" in [n["body"] for n in acme]


def test_archive_hides_without_deleting(client, db_url):
    note_id = client.post("/notes", json={"body": "to archive"}, headers={"x-api-key": "key-globex"}).json()["id"]
    assert client.post(f"/notes/{note_id}/archive", headers={"x-api-key": "key-acme"}).json() == {"archived": False}
    assert client.post(f"/notes/{note_id}/archive", headers={"x-api-key": "key-globex"}).json() == {"archived": True}
    with psycopg.connect(db_url) as owner:
        assert owner.execute("SELECT archived_at IS NOT NULL FROM notes WHERE id = %s", (note_id,)).fetchone()[0]


def test_key_store_down_is_503_not_401(client, monkeypatch):
    def broken(conn, raw_key):
        raise keys.KeyStoreUnavailable("OperationalError")

    monkeypatch.setattr("tenant_rls.fastapi.resolve_tenant", broken)
    r = client.get("/notes", headers={"x-api-key": "key-acme"})
    assert r.status_code == 503


def test_operational_error_becomes_key_store_unavailable(monkeypatch):
    class Boom:
        def transaction(self):
            raise psycopg.OperationalError("connection refused")

    with pytest.raises(keys.KeyStoreUnavailable):
        keys.resolve_tenant(Boom(), "key-acme")
