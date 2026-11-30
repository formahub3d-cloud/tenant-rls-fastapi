-- tenant-rls-fastapi · schema
-- Run as the database owner. Idempotent: safe to run twice.
--
-- Three ideas:
--   1. Every table with client data carries tenant_id, has row-level security
--      FORCED, and its policy reads the tenant from a transaction-local setting
--      (app.tenant) that only the server sets.
--   2. The application connects as app_rw: no BYPASSRLS, no DELETE anywhere.
--      "Deleting" means archiving.
--   3. The usage ledger is append-only: INSERT and SELECT, nothing else,
--      enforced by grants AND by a trigger (so even the owner cannot rewrite it
--      by mistake).

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_rw') THEN
    CREATE ROLE app_rw NOLOGIN NOBYPASSRLS;
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS tenants (
  id          text PRIMARY KEY,
  name        text NOT NULL,
  archived_at timestamptz
);

-- API keys are stored only as SHA-256 hashes.
CREATE TABLE IF NOT EXISTS api_keys (
  key_hash    text PRIMARY KEY,
  tenant_id   text NOT NULL REFERENCES tenants(id),
  revoked_at  timestamptz
);

-- Example of tenant data.
CREATE TABLE IF NOT EXISTS notes (
  id          bigserial PRIMARY KEY,
  tenant_id   text NOT NULL REFERENCES tenants(id),
  body        text NOT NULL,
  created_at  timestamptz NOT NULL DEFAULT now(),
  archived_at timestamptz
);

CREATE TABLE IF NOT EXISTS usage_ledger (
  id          bigserial PRIMARY KEY,
  tenant_id   text NOT NULL REFERENCES tenants(id),
  kind        text NOT NULL,
  units       bigint NOT NULL CHECK (units >= 0),
  created_at  timestamptz NOT NULL DEFAULT now()
);

-- Row-level security, forced also on the table owner.
ALTER TABLE notes        ENABLE ROW LEVEL SECURITY;
ALTER TABLE notes        FORCE  ROW LEVEL SECURITY;
ALTER TABLE usage_ledger ENABLE ROW LEVEL SECURITY;
ALTER TABLE usage_ledger FORCE  ROW LEVEL SECURITY;
ALTER TABLE api_keys     ENABLE ROW LEVEL SECURITY;
ALTER TABLE api_keys     FORCE  ROW LEVEL SECURITY;

-- current_setting(..., true) returns NULL when unset, and NULL matches nothing:
-- a query that forgot to set the tenant sees zero rows instead of all rows.
DROP POLICY IF EXISTS notes_tenant ON notes;
CREATE POLICY notes_tenant ON notes
  USING (tenant_id = current_setting('app.tenant', true))
  WITH CHECK (tenant_id = current_setting('app.tenant', true));

DROP POLICY IF EXISTS ledger_tenant ON usage_ledger;
CREATE POLICY ledger_tenant ON usage_ledger
  USING (tenant_id = current_setting('app.tenant', true))
  WITH CHECK (tenant_id = current_setting('app.tenant', true));

-- No policy on api_keys for app_rw: the app cannot read keys at all.
-- It resolves a key only through the function below.

GRANT USAGE ON SCHEMA public TO app_rw;
GRANT SELECT ON tenants TO app_rw;
GRANT SELECT, INSERT ON notes TO app_rw;
GRANT UPDATE (archived_at) ON notes TO app_rw;
GRANT SELECT, INSERT ON usage_ledger TO app_rw;
GRANT USAGE ON SEQUENCE notes_id_seq, usage_ledger_id_seq TO app_rw;
REVOKE DELETE, TRUNCATE ON notes, usage_ledger, tenants, api_keys FROM app_rw;

-- Key -> tenant, without giving the app read access to the key table.
CREATE OR REPLACE FUNCTION resolve_tenant(p_key_hash text)
RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT k.tenant_id
    FROM api_keys k JOIN tenants t ON t.id = k.tenant_id
   WHERE k.key_hash = p_key_hash
     AND k.revoked_at IS NULL
     AND t.archived_at IS NULL
$$;
REVOKE ALL ON FUNCTION resolve_tenant(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION resolve_tenant(text) TO app_rw;

-- SECURITY DEFINER runs as the owner, and FORCE RLS applies to the owner too,
-- so the owner needs its own policy on api_keys.
DROP POLICY IF EXISTS api_keys_owner ON api_keys;
CREATE POLICY api_keys_owner ON api_keys TO CURRENT_USER USING (true);

-- The ledger never changes after it is written.
CREATE OR REPLACE FUNCTION ledger_is_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'usage_ledger is append-only (% refused)', TG_OP;
END $$;

DROP TRIGGER IF EXISTS ledger_append_only ON usage_ledger;
CREATE TRIGGER ledger_append_only
  BEFORE UPDATE OR DELETE ON usage_ledger
  FOR EACH ROW EXECUTE FUNCTION ledger_is_append_only();

DROP TRIGGER IF EXISTS ledger_no_truncate ON usage_ledger;
CREATE TRIGGER ledger_no_truncate
  BEFORE TRUNCATE ON usage_ledger
  FOR EACH STATEMENT EXECUTE FUNCTION ledger_is_append_only();
