"""Minimal example: notes per tenant, usage recorded in the ledger.

    DATABASE_URL=postgresql://owner@localhost/demo uvicorn example.app:app
"""

from __future__ import annotations

import os
from typing import Iterator

import psycopg
from fastapi import Depends, FastAPI
from pydantic import BaseModel

from tenant_rls import record_usage, tenant_session
from tenant_rls.fastapi import make_tenant_dependency

app = FastAPI(title="tenant-rls-fastapi example")


def get_conn() -> Iterator[psycopg.Connection]:
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        yield conn


current_tenant = make_tenant_dependency(get_conn)


class NoteIn(BaseModel):
    body: str
    # A client may try to send this. It is accepted by the model and ignored.
    tenant_id: str | None = None


@app.get("/notes")
def list_notes(ctx=Depends(current_tenant)):
    conn, tenant_id = ctx
    with tenant_session(conn, tenant_id) as cur:
        cur.execute("SELECT id, body FROM notes WHERE tenant_id = %s AND archived_at IS NULL ORDER BY id", (tenant_id,))
        rows = cur.fetchall()
    return [{"id": r[0], "body": r[1]} for r in rows]


@app.post("/notes", status_code=201)
def add_note(note: NoteIn, ctx=Depends(current_tenant)):
    conn, tenant_id = ctx
    with tenant_session(conn, tenant_id) as cur:
        cur.execute("INSERT INTO notes (tenant_id, body) VALUES (%s, %s) RETURNING id", (tenant_id, note.body))
        note_id = cur.fetchone()[0]
        record_usage(cur, tenant_id, "note.create", 1)
    return {"id": note_id}


@app.post("/notes/{note_id}/archive")
def archive_note(note_id: int, ctx=Depends(current_tenant)):
    conn, tenant_id = ctx
    with tenant_session(conn, tenant_id) as cur:
        cur.execute(
            "UPDATE notes SET archived_at = now() WHERE id = %s AND tenant_id = %s AND archived_at IS NULL",
            (note_id, tenant_id),
        )
        changed = cur.rowcount
    return {"archived": changed == 1}
