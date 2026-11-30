# tenant-rls-fastapi

Per-tenant isolation for **FastAPI + Postgres**, enforced by the database rather than by remembering a `WHERE` clause.

This is the pattern behind [Divina](https://www.formahub.it/divina), the AI operating system for businesses built by FORMA, extracted into a small library you can read in ten minutes and adapt. It's not the Divina code itself, only the parts that keep one client's data away from another.

## What it guarantees

| Rule | How |
|---|---|
| A query sees only its tenant's rows | Row-level security **forced** on every client table; the policy reads `app.tenant` |
| The tenant is decided by the server | Resolved from a hashed API key (or your signed session), never from a body, header or query field |
| Forgetting the tenant shows nothing, not everything | `current_setting('app.tenant', true)` is `NULL` when unset, and `NULL` matches no row |
| The setting can't leak between requests | `set_config(..., true)` is local to the transaction, so pooled connections start clean |
| The app can't read the key table | Keys are resolved through a `SECURITY DEFINER` function; `app_rw` has no policy on `api_keys` |
| Nothing is deleted | `app_rw` has no `DELETE`/`TRUNCATE`; the only update on `notes` is `archived_at` |
| Usage is append-only | Grants (`INSERT`, `SELECT`) **and** a trigger that refuses `UPDATE`/`DELETE`/`TRUNCATE`, even for the owner |
| "Wrong key" and "database down" are different answers | Unknown or revoked key → **401**; key store unreachable → **503**, so clients retry during a deploy instead of being told their key is wrong |

## Use it

```bash
pip install fastapi "psycopg[binary]"
psql "$OWNER_URL" -f sql/001_schema.sql        # idempotent, run as the owner
psql "$OWNER_URL" -c "GRANT app_rw TO your_login_role"
```

```python
from tenant_rls import tenant_session, record_usage
from tenant_rls.fastapi import make_tenant_dependency

current_tenant = make_tenant_dependency(get_conn)   # your pooled-connection dependency

@app.get("/notes")
def list_notes(ctx=Depends(current_tenant)):
    conn, tenant_id = ctx
    with tenant_session(conn, tenant_id) as cur:      # SET LOCAL ROLE app_rw + app.tenant
        cur.execute("SELECT id, body FROM notes WHERE tenant_id = %s", (tenant_id,))
        return cur.fetchall()
```

Keep the explicit `WHERE tenant_id = %s` too: RLS is the safety net, not an excuse to drop it. A full example is in `example/app.py`.

## Tests

The tests run against a **real Postgres**, because RLS can't be mocked:

```bash
pip install pytest httpx
TEST_DATABASE_URL=postgresql://owner@localhost:5432/postgres pytest -q
```

The suite creates and drops its own database. It checks cross-tenant reads and writes, missing tenant, leaks between transactions, refused deletes, the append-only ledger, key resolution (valid, unknown, revoked, archived tenant) and 401 versus 503. Each guarantee was checked by breaking it on purpose (no RLS, `DELETE` granted, no ledger trigger, non-local setting) and watching a test fail.

## Status

Small and stable on purpose. Issues and PRs are welcome, especially ports to other drivers (asyncpg, SQLAlchemy) and other frameworks.

MIT © 2026 Lock Light S.r.l. (FORMA)
