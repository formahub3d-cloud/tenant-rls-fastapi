"""API key -> tenant, decided on the server.

Two outcomes must never be confused:

* the key is unknown or revoked  -> the caller gets 401 (retrying won't help);
* the key store can't be reached -> the caller gets 503 (retry shortly).

Treating a database hiccup as "unknown key" tells a legitimate client that
their credentials are wrong, typically during a deploy or a restart.
"""

from __future__ import annotations

import hashlib

import psycopg

from .db import APP_ROLE


class KeyStoreUnavailable(Exception):
    """The key lookup failed for a transient reason (network, pool, timeout)."""


def hash_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def resolve_tenant(conn: psycopg.Connection, raw_key: str | None) -> str | None:
    """Return the tenant id for ``raw_key``, or ``None`` if the key is not valid.

    Raises ``KeyStoreUnavailable`` when the lookup itself fails. Never logs the
    key or its hash.
    """
    if not raw_key:
        return None
    try:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(f"SET LOCAL ROLE {APP_ROLE}")
                cur.execute("SELECT resolve_tenant(%s)", (hash_key(raw_key),))
                row = cur.fetchone()
    except psycopg.OperationalError as exc:
        raise KeyStoreUnavailable(type(exc).__name__) from None
    return row[0] if row and row[0] else None
