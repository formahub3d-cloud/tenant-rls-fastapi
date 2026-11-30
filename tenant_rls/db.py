"""Transactions bound to one tenant.

Every query on client data runs inside ``tenant_session``. It opens a
transaction, switches to the ``app_rw`` role (no BYPASSRLS) and sets
``app.tenant`` with ``set_config(..., true)``: the setting is local to the
transaction, so it can never leak to the next request that reuses the pooled
connection.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

import psycopg

APP_ROLE = "app_rw"


class TenantUnresolved(Exception):
    """Raised when a session is opened without a tenant."""


@contextmanager
def tenant_session(conn: psycopg.Connection, tenant_id: str) -> Iterator[psycopg.Cursor]:
    """Yield a cursor whose every statement is confined to ``tenant_id``.

    ``tenant_id`` must come from the server (a resolved API key or a signed
    session), never from a request body, header or query string.
    """
    if not tenant_id or not isinstance(tenant_id, str):
        raise TenantUnresolved("no tenant for this session")
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(f"SET LOCAL ROLE {APP_ROLE}")
            cur.execute("SELECT set_config('app.tenant', %s, true)", (tenant_id,))
            yield cur
