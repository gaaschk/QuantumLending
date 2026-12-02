# Auth and RBAC schema

This is the first-migration contract for TASK-2 (ORM), TASK-3 (Alembic), and TASK-7 (seed). It supersedes the earlier design and bootstrap drafts. The SQL below is a PostgreSQL reference, not a second migration or an application startup hook.

## Identity and access

- `users.id` is the durable identity. Email is the only login identifier. Trim email input and use a bound query equivalent to `lower(users.email) = lower(:email)` so lookup and uniqueness use the same PostgreSQL case folding. Preserve the stored spelling; do not apply provider-specific alias rules. The case-insensitive uniqueness index also reserves addresses for inactive, locked, and soft-deleted accounts.
- `username` is required and case-sensitive for compatibility with existing callers; it is not an alternate login identifier. Role and permission names are exact, case-sensitive keys. Supply nonempty, validated names and email at the application boundary.
- A user is eligible for access only when active, unlocked, and not deleted. A soft delete sets `deleted_at` and clears `is_active` in the same update. Soft deletion does not cascade, revoke stored grants, or itself invalidate sessions. Session revocation, permission cache invalidation, and explicit grant review before restoring a user belong in the service layer. Inactive roles and inactive permissions never contribute effective grants. All permission checks default to deny.
- Both mappings are many-to-many. Keep the UUID row IDs and `assigned_at` used by callers, and enforce one row per pair. Cascades remove only dependent grants; they never remove the user, role, or permission at the other end. The second-column indexes support reverse lookups and cascading deletes.
- `created_by_id` and `updated_by_id` are nullable actor IDs. `SET NULL` preserves the referencing row but does not preserve a deleted actor's identity. These fields and timestamps are not an immutable audit log. Maintain `updated_at` on every application update, including bulk and direct SQL writes; the database defaults initialize timestamps on insert only. `last_login` records a successful login, not an attempt.
- Store encoded password hashes only, with no database or runtime default password. Defer password reset storage and workflows: a later revision should store a unique digest of a random high-entropy token, never the bearer token, and record expiry and consumption. The service must consume valid tokens atomically with the password change. `last_password_reset` is a nullable account timestamp, not a token. Session storage, SSO, tenant scoping, and immutable audit events are also outside this revision; baseline grants are global.

## PostgreSQL reference DDL

Requires PostgreSQL 13 or newer for built-in `gen_random_uuid()`; no extension is needed. Run only against an empty disposable schema when validating this reference. The unique constraints on username and role/permission names already create B-tree indexes; do not add redundant indexes.

```sql
CREATE TABLE users (
    id uuid DEFAULT gen_random_uuid() CONSTRAINT pk_users PRIMARY KEY,
    email varchar(255) NOT NULL,
    username varchar(150) NOT NULL CONSTRAINT uq_users_username UNIQUE,
    hashed_password text NOT NULL,
    is_active boolean NOT NULL DEFAULT true,
    is_locked boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    last_login timestamptz,
    deleted_at timestamptz,
    phone varchar(32),
    locale varchar(10),
    last_password_reset timestamptz,
    created_by_id uuid CONSTRAINT fk_users_created_by_id REFERENCES users (id) ON DELETE SET NULL,
    updated_by_id uuid CONSTRAINT fk_users_updated_by_id REFERENCES users (id) ON DELETE SET NULL,
    CONSTRAINT ck_users_deleted_inactive CHECK (deleted_at IS NULL OR NOT is_active)
);
CREATE UNIQUE INDEX ux_users_email_lower ON users (lower(email));

CREATE TABLE roles (
    id uuid DEFAULT gen_random_uuid() CONSTRAINT pk_roles PRIMARY KEY,
    name varchar(100) NOT NULL CONSTRAINT uq_roles_name UNIQUE,
    description text,
    is_active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    created_by_id uuid CONSTRAINT fk_roles_created_by_id REFERENCES users (id) ON DELETE SET NULL,
    updated_by_id uuid CONSTRAINT fk_roles_updated_by_id REFERENCES users (id) ON DELETE SET NULL
);

CREATE TABLE permissions (
    id uuid DEFAULT gen_random_uuid() CONSTRAINT pk_permissions PRIMARY KEY,
    name varchar(100) NOT NULL CONSTRAINT uq_permissions_name UNIQUE,
    description text,
    is_active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    created_by_id uuid CONSTRAINT fk_permissions_created_by_id REFERENCES users (id) ON DELETE SET NULL,
    updated_by_id uuid CONSTRAINT fk_permissions_updated_by_id REFERENCES users (id) ON DELETE SET NULL
);

CREATE TABLE user_roles (
    id uuid DEFAULT gen_random_uuid() CONSTRAINT pk_user_roles PRIMARY KEY,
    user_id uuid NOT NULL CONSTRAINT fk_user_roles_user_id REFERENCES users (id) ON DELETE CASCADE,
    role_id uuid NOT NULL CONSTRAINT fk_user_roles_role_id REFERENCES roles (id) ON DELETE CASCADE,
    assigned_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_user_roles_user_id_role_id UNIQUE (user_id, role_id)
);
CREATE INDEX ix_user_roles_role_id ON user_roles (role_id);

CREATE TABLE role_permissions (
    id uuid DEFAULT gen_random_uuid() CONSTRAINT pk_role_permissions PRIMARY KEY,
    role_id uuid NOT NULL CONSTRAINT fk_role_permissions_role_id REFERENCES roles (id) ON DELETE CASCADE,
    permission_id uuid NOT NULL CONSTRAINT fk_role_permissions_permission_id REFERENCES permissions (id) ON DELETE CASCADE,
    assigned_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_role_permissions_role_id_permission_id UNIQUE (role_id, permission_id)
);
CREATE INDEX ix_role_permissions_permission_id ON role_permissions (permission_id);
```

## ORM and migration handoff

1. Map the five classes in `app/auth/models.py` on `app.db.Base`. Resolve the two user self-references explicitly by foreign key and `remote_side`. Map the two link classes as association objects. If convenience proxies are writable, give them creators that construct the corresponding association object.
2. Map `uuid` to Python `uuid.UUID`, use timezone-aware `DateTime`, and mirror server defaults, names, expressions, and delete actions in SQLAlchemy metadata. Do not introduce a second Base or register the superseded `app/models/auth.py` draft.
3. TASK-3 adds an Alembic revision in `alembic/versions/` with `down_revision = "0001_baseline"`, not a second root. Import the auth models before assigning `target_metadata` in `alembic/env.py`; keep database URL handling in `app.db`. Upgrade in DDL order. Downgrade in reverse table order; dropping a table removes its indexes. Downgrade destroys auth data and is not the normal way to roll back application code.
4. Verify one head and a clean upgrade from `0001_baseline`, metadata parity, downgrade to baseline, and another upgrade on disposable PostgreSQL. Check constraints from the database, not just from ORM objects: case-variant email and duplicate usernames/names/grants are rejected, dangling grants fail, actor deletion nulls audit IDs, and membership deletion cascades as specified. Never stamp an unknown or divergent local draft database as current. Inventory it first and stop for a separate reconciliation plan if it contains data that must be kept.

## Seed handoff

TASK-7 should seed an approved role-to-permission allowlist after migration, in one transaction. The current draft catalog names are `admin`, `editor`, `viewer` and `read_users`, `write_users`, `delete_users`, `assign_roles`, `read_permissions`, `write_permissions`; this schema does not grant any of them by default. Seed approved mappings only. Use database uniqueness for concurrent retries, including `lower(email)` for identity lookups and the named pair constraints for grants. Do not reset an existing password, auto-promote an existing account found by email or username, or overwrite a disabled account on rerun. Bootstrap an admin only by an explicit operator action with externally supplied credentials, never at normal application startup or in the schema migration.
