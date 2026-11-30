"""FastAPI glue: the tenant comes from the API key, resolved on the server."""

from __future__ import annotations

from typing import Callable, Iterator

import psycopg
from fastapi import Depends, Header, HTTPException

from .keys import KeyStoreUnavailable, resolve_tenant


def make_tenant_dependency(get_conn: Callable[[], Iterator[psycopg.Connection]]):
    """Build a dependency that yields ``(conn, tenant_id)``.

    ``get_conn`` is your own dependency that yields a pooled connection. Any
    ``tenant_id`` field the client might send in a body or header is ignored:
    only the resolved key decides.
    """

    def current_tenant(
        conn: psycopg.Connection = Depends(get_conn),
        x_api_key: str | None = Header(default=None),
    ):
        try:
            tenant_id = resolve_tenant(conn, x_api_key)
        except KeyStoreUnavailable:
            raise HTTPException(status_code=503, detail="temporarily unavailable, retry shortly")
        if tenant_id is None:
            raise HTTPException(status_code=401, detail="invalid API key")
        return conn, tenant_id

    return current_tenant
