import psycopg
import pytest

from tenant_rls import TenantUnresolved, record_usage, resolve_tenant, tenant_session


def bodies(cur, tenant):
    cur.execute("SELECT body FROM notes WHERE tenant_id = %s ORDER BY id", (tenant,))
    return [r[0] for r in cur.fetchall()]


def test_a_tenant_sees_only_its_rows(conn):
    with tenant_session(conn, "acme") as cur:
        cur.execute("SELECT DISTINCT tenant_id FROM notes")
        assert {r[0] for r in cur.fetchall()} == {"acme"}


def test_asking_for_another_tenant_returns_nothing(conn):
    with tenant_session(conn, "acme") as cur:
        assert bodies(cur, "globex") == []


def test_no_tenant_set_means_no_rows(conn):
    with conn.transaction():
        conn.execute("SET LOCAL ROLE app_rw")
        assert conn.execute("SELECT count(*) FROM notes").fetchone()[0] == 0


def test_empty_tenant_is_refused(conn):
    with pytest.raises(TenantUnresolved):
        with tenant_session(conn, ""):
            pass


def test_writing_for_another_tenant_is_refused(conn):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with tenant_session(conn, "acme") as cur:
            cur.execute("INSERT INTO notes (tenant_id, body) VALUES ('globex', 'planted')")


def test_delete_is_not_granted(conn):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with tenant_session(conn, "acme") as cur:
            cur.execute("DELETE FROM notes")


def test_archiving_is_the_only_update(conn):
    with tenant_session(conn, "acme") as cur:
        cur.execute("UPDATE notes SET archived_at = now() WHERE body = 'never matches'")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with tenant_session(conn, "acme") as cur:
            cur.execute("UPDATE notes SET body = 'rewritten'")


def test_tenant_setting_does_not_leak_to_the_next_transaction(conn):
    with tenant_session(conn, "acme"):
        pass
    value = conn.execute("SELECT current_setting('app.tenant', true)").fetchone()[0]
    assert value in (None, "")


def test_app_role_cannot_read_api_keys(conn):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with tenant_session(conn, "acme") as cur:
            cur.execute("SELECT * FROM api_keys")


def test_ledger_is_append_only_even_for_the_owner(conn):
    with tenant_session(conn, "acme") as cur:
        record_usage(cur, "acme", "chat", 10)
    with pytest.raises(psycopg.errors.RaiseException):
        with conn.transaction():
            conn.execute("UPDATE usage_ledger SET units = 0")
    with pytest.raises(psycopg.errors.RaiseException):
        with conn.transaction():
            conn.execute("DELETE FROM usage_ledger")


def test_ledger_rows_are_per_tenant(conn):
    with tenant_session(conn, "globex") as cur:
        record_usage(cur, "globex", "chat", 3)
    with tenant_session(conn, "acme") as cur:
        cur.execute("SELECT DISTINCT tenant_id FROM usage_ledger")
        assert {r[0] for r in cur.fetchall()} <= {"acme"}
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with tenant_session(conn, "acme") as cur:
            record_usage(cur, "globex", "chat", 1)


@pytest.mark.parametrize(
    "key,expected",
    [("key-acme", "acme"), ("key-globex", "globex"), ("key-revoked", None), ("key-gone", None), ("nope", None), (None, None)],
)
def test_resolve_tenant(conn, key, expected):
    assert resolve_tenant(conn, key) == expected
