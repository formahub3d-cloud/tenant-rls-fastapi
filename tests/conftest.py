import os
import pathlib
import uuid

import psycopg
import pytest

SCHEMA = (pathlib.Path(__file__).parent.parent / "sql" / "001_schema.sql").read_text()
ADMIN_URL = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture(scope="session")
def db_url():
    """A fresh database per test run, created from TEST_DATABASE_URL."""
    if not ADMIN_URL:
        pytest.skip("set TEST_DATABASE_URL to a Postgres you can create databases on")
    name = "rls_test_" + uuid.uuid4().hex[:8]
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{name}"')
    url = psycopg.conninfo.make_conninfo(ADMIN_URL, dbname=name)
    with psycopg.connect(url, autocommit=True) as owner:
        owner.execute(SCHEMA)
        owner.execute(SCHEMA)  # idempotent
        owner.execute("INSERT INTO tenants (id, name) VALUES ('acme', 'Acme'), ('globex', 'Globex'), ('gone', 'Gone')")
        owner.execute("UPDATE tenants SET archived_at = now() WHERE id = 'gone'")
        from tenant_rls import hash_key

        for key, tenant, revoked in [
            ("key-acme", "acme", False),
            ("key-globex", "globex", False),
            ("key-revoked", "acme", True),
            ("key-gone", "gone", False),
        ]:
            owner.execute(
                "INSERT INTO api_keys (key_hash, tenant_id, revoked_at) VALUES (%s, %s, CASE WHEN %s THEN now() END)",
                (hash_key(key), tenant, revoked),
            )
        owner.execute("INSERT INTO notes (tenant_id, body) VALUES ('acme', 'acme secret'), ('globex', 'globex secret')")
    yield url
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')


@pytest.fixture
def conn(db_url):
    with psycopg.connect(db_url) as c:
        yield c
