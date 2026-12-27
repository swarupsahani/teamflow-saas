-- TeamFlow SaaS PostgreSQL Role & Row-Level Security (RLS) Bootstrap
-- Run as privileged migration role (teamflow_admin) AFTER Django and Alembic migrations.
-- Guarantees:
--   1. Application role (`teamflow_app`) does NOT own tables.
--   2. Application role has NOBYPASSRLS, NOSUPERUSER, NOCREATEDB, NOCREATEROLE.
--   3. Every tenant-owned table has ENABLE + FORCE ROW LEVEL SECURITY using transaction-local app.tenant_id.

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'teamflow_app') THEN
        CREATE ROLE teamflow_app WITH LOGIN PASSWORD 'local-dev-app-password-change-me'
            NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOREPLICATION;
    ELSE
        ALTER ROLE teamflow_app WITH NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOREPLICATION;
    END IF;
END
$$;

GRANT USAGE ON SCHEMA public TO teamflow_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO teamflow_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO teamflow_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO teamflow_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO teamflow_app;

-- Enable & force RLS on every tenant-scoped table
DO $$
DECLARE
    tbl text;
    pol text;
    tenant_tables text[] := ARRAY[
        'roles',
        'memberships',
        'invitations',
        'oauth_clients',
        'projects',
        'tasks',
        'comments',
        'billing_accounts',
        'usage_records',
        'notifications',
        'audit_logs',
        'webhook_endpoints',
        'webhook_deliveries',
        'api_idempotency_records',
        'api_request_logs'
    ];
BEGIN
    FOREACH tbl IN ARRAY tenant_tables LOOP
        IF EXISTS (
            SELECT FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name = tbl
        ) THEN
            pol := tbl || '_tenant_isolation';
            EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY;', tbl);
            EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY;', tbl);
            EXECUTE format('DROP POLICY IF EXISTS %I ON %I;', pol, tbl);
            EXECUTE format(
                'CREATE POLICY %I ON %I FOR ALL TO teamflow_app '
                'USING (tenant_id = NULLIF(current_setting(''app.tenant_id'', true), '''')::uuid) '
                'WITH CHECK (tenant_id = NULLIF(current_setting(''app.tenant_id'', true), '''')::uuid);',
                pol,
                tbl
            );
        END IF;
    END LOOP;
END
$$;

-- Safe SECURITY DEFINER helper to resolve an OAuth2 client record before app.tenant_id is known
CREATE OR REPLACE FUNCTION resolve_oauth_client(p_client_id text)
RETURNS TABLE (
    id uuid,
    tenant_id uuid,
    client_id varchar,
    secret_hash varchar,
    scopes jsonb,
    is_active boolean
)
LANGUAGE sql
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT id, tenant_id, client_id, secret_hash, scopes, is_active
    FROM oauth_clients
    WHERE client_id = p_client_id AND is_active = true
    LIMIT 1;
$$;

REVOKE ALL ON FUNCTION resolve_oauth_client(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION resolve_oauth_client(text) TO teamflow_app;

-- Safe SECURITY DEFINER helper to resolve a user's active membership(s) at login/refresh
-- before app.tenant_id is known, without disabling RLS on memberships/roles.
CREATE OR REPLACE FUNCTION resolve_user_membership(p_user_id uuid, p_tenant_slug text DEFAULT NULL)
RETURNS TABLE (
    membership_id uuid,
    tenant_id uuid,
    role_name varchar,
    role_permissions jsonb
)
LANGUAGE sql
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT m.id, m.tenant_id, r.name, r.permissions
    FROM memberships m
    JOIN tenants t ON t.id = m.tenant_id
    JOIN roles r ON r.id = m.role_id
    WHERE m.user_id = p_user_id
      AND m.is_active = true
      AND t.is_active = true
      AND (p_tenant_slug IS NULL OR t.slug = p_tenant_slug)
    ORDER BY m.created_at ASC
    LIMIT 1;
$$;

REVOKE ALL ON FUNCTION resolve_user_membership(uuid, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION resolve_user_membership(uuid, text) TO teamflow_app;

-- Safe SECURITY DEFINER helper to resolve an invitation's tenant_id by token hash
CREATE OR REPLACE FUNCTION resolve_invitation_by_hash(p_token_hash text)
RETURNS TABLE (
    invitation_id uuid,
    tenant_id uuid
)
LANGUAGE sql
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT id, tenant_id
    FROM invitations
    WHERE token_hash = p_token_hash
    LIMIT 1;
$$;

REVOKE ALL ON FUNCTION resolve_invitation_by_hash(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION resolve_invitation_by_hash(text) TO teamflow_app;
