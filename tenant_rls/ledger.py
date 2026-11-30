"""Append-only usage ledger."""

from __future__ import annotations

import psycopg


def record_usage(cur: psycopg.Cursor, tenant_id: str, kind: str, units: int) -> int:
    """Append one usage row for the tenant of the current ``tenant_session``.

    The row's tenant must match the session's tenant: the RLS ``WITH CHECK``
    refuses anything else. Rows are never updated or deleted; corrections are
    new rows.
    """
    if units < 0:
        raise ValueError("units must be >= 0")
    cur.execute(
        "INSERT INTO usage_ledger (tenant_id, kind, units) VALUES (%s, %s, %s) RETURNING id",
        (tenant_id, kind, units),
    )
    return cur.fetchone()[0]
