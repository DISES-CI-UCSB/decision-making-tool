-- Initial PostgreSQL 16 schema for DISES Priorizando la Naturaleza
-- Replaces Cloud Firestore collections (users, userDirectory, sirapAccessRequests,
-- savedSolutionScenarios, manifestStyleRequests), Google Identity Platform MFA/sessions,
-- and SQLite detailed_species_jobs.

CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS users (
    uid VARCHAR(128) PRIMARY KEY,
    google_sub VARCHAR(128) UNIQUE,
    email VARCHAR(320) NOT NULL,
    display_name VARCHAR(255) NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'denied')),
    role VARCHAR(32) NOT NULL DEFAULT 'user'
        CHECK (role IN ('user', 'sirap-user', 'sirap-admin', 'super-admin')),
    tier SMALLINT NOT NULL DEFAULT 2
        CHECK (
            (role = 'super-admin' AND tier = 3)
            OR (role <> 'super-admin' AND tier = 2)
        ),
    allowed_sirap_ids TEXT[] NOT NULL DEFAULT '{}'::TEXT[]
        CHECK (allowed_sirap_ids <@ ARRAY['orinoquia', 'eje-cafetero']::TEXT[]),
    administered_sirap_ids TEXT[] NOT NULL DEFAULT '{}'::TEXT[]
        CHECK (administered_sirap_ids <@ ARRAY['orinoquia', 'eje-cafetero']::TEXT[]),
    mfa_enrolled_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_by VARCHAR(128) NULL REFERENCES users(uid),
    CONSTRAINT users_role_matches_scopes CHECK (
        role = 'super-admin'
        OR (
            role = 'user'
            AND cardinality(allowed_sirap_ids) = 0
            AND cardinality(administered_sirap_ids) = 0
        )
        OR (
            role = 'sirap-user'
            AND cardinality(allowed_sirap_ids) > 0
            AND cardinality(administered_sirap_ids) = 0
        )
        OR (
            role = 'sirap-admin'
            AND cardinality(administered_sirap_ids) > 0
            AND administered_sirap_ids <@ allowed_sirap_ids
        )
    )
);

CREATE INDEX IF NOT EXISTS idx_users_status ON users (status);
CREATE INDEX IF NOT EXISTS idx_users_email_lower ON users (lower(email));
CREATE INDEX IF NOT EXISTS idx_users_allowed_sirap_gin ON users USING GIN (allowed_sirap_ids);
CREATE INDEX IF NOT EXISTS idx_users_administered_sirap_gin ON users USING GIN (administered_sirap_ids);

CREATE OR REPLACE VIEW v_user_directory AS
SELECT
    uid,
    email,
    display_name,
    status,
    updated_at
FROM users
WHERE status = 'active';

CREATE TABLE IF NOT EXISTS user_mfa_factors (
    id VARCHAR(64) PRIMARY KEY,
    uid VARCHAR(128) NOT NULL REFERENCES users(uid) ON DELETE CASCADE,
    factor_type VARCHAR(32) NOT NULL DEFAULT 'totp'
        CHECK (factor_type = 'totp'),
    display_name VARCHAR(128) NOT NULL DEFAULT 'Authenticator app',
    secret_ciphertext TEXT NOT NULL,
    algorithm VARCHAR(16) NOT NULL DEFAULT 'SHA1',
    digits SMALLINT NOT NULL DEFAULT 6 CHECK (digits = 6),
    period_seconds SMALLINT NOT NULL DEFAULT 30 CHECK (period_seconds = 30),
    status VARCHAR(16) NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'active', 'revoked')),
    enrollment_expires_at TIMESTAMPTZ NOT NULL,
    verified_at TIMESTAMPTZ NULL,
    revoked_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_user_mfa_one_active_totp
    ON user_mfa_factors (uid, factor_type)
    WHERE status = 'active';
CREATE INDEX IF NOT EXISTS idx_user_mfa_uid_status
    ON user_mfa_factors (uid, status);

CREATE TABLE IF NOT EXISTS totp_used_steps (
    uid VARCHAR(128) NOT NULL REFERENCES users(uid) ON DELETE CASCADE,
    factor_id VARCHAR(64) NOT NULL REFERENCES user_mfa_factors(id) ON DELETE CASCADE,
    time_step BIGINT NOT NULL,
    used_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (uid, factor_id, time_step)
);

CREATE TABLE IF NOT EXISTS user_sessions (
    session_id VARCHAR(64) PRIMARY KEY,
    uid VARCHAR(128) NOT NULL REFERENCES users(uid) ON DELETE CASCADE,
    refresh_token_hash VARCHAR(64) NOT NULL UNIQUE,
    totp_verified BOOLEAN NOT NULL DEFAULT FALSE,
    second_factor_id VARCHAR(64) NULL REFERENCES user_mfa_factors(id) ON DELETE SET NULL,
    auth_provider VARCHAR(32) NOT NULL DEFAULT 'google.com',
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_user_sessions_uid ON user_sessions (uid);
CREATE INDEX IF NOT EXISTS idx_user_sessions_expires_at ON user_sessions (expires_at);

CREATE TABLE IF NOT EXISTS sirap_access_requests (
    uid VARCHAR(128) NOT NULL REFERENCES users(uid) ON DELETE CASCADE,
    sirap_id VARCHAR(64) NOT NULL CHECK (sirap_id IN ('orinoquia', 'eje-cafetero')),
    email VARCHAR(320) NOT NULL,
    display_name VARCHAR(255) NOT NULL,
    status VARCHAR(16) NOT NULL CHECK (status IN ('pending', 'approved', 'denied')),
    reason TEXT NULL,
    requested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at TIMESTAMPTZ NULL,
    decided_by VARCHAR(128) NULL REFERENCES users(uid),
    PRIMARY KEY (uid, sirap_id),
    CONSTRAINT sirap_no_self_approval CHECK (
        NOT (status = 'approved' AND decided_by = uid)
    )
);

CREATE INDEX IF NOT EXISTS idx_sirap_requests_sirap_status
    ON sirap_access_requests (sirap_id, status);

CREATE TABLE IF NOT EXISTS saved_solution_scenarios (
    uid VARCHAR(128) NOT NULL REFERENCES users(uid) ON DELETE CASCADE,
    id VARCHAR(128) NOT NULL,
    solution_id VARCHAR(128) NOT NULL,
    label VARCHAR(80) NOT NULL CHECK (char_length(label) BETWEEN 1 AND 80),
    solution_name VARCHAR(255) NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (uid, id)
);

CREATE INDEX IF NOT EXISTS idx_saved_scenarios_uid_updated
    ON saved_solution_scenarios (uid, updated_at DESC);

CREATE TABLE IF NOT EXISTS manifest_style_requests (
    id VARCHAR(128) PRIMARY KEY,
    editor_name VARCHAR(255) NOT NULL,
    source_manifest_url TEXT NOT NULL,
    base_manifest_version VARCHAR(128) NULL,
    base_manifest_generated_at VARCHAR(128) NULL,
    diff_summary JSONB NOT NULL DEFAULT '{}'::jsonb,
    style_changes JSONB NOT NULL DEFAULT '{}'::jsonb,
    status VARCHAR(32) NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'published', 'rejected')),
    created_by_uid VARCHAR(128) NOT NULL,
    created_by_email VARCHAR(320) NOT NULL,
    created_by_display_name VARCHAR(255) NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE IF NOT EXISTS detailed_species_jobs (
    job_id TEXT PRIMARY KEY,
    work_key TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'complete', 'failed', 'cancelled')),
    payload_json TEXT NOT NULL,
    result_json TEXT NULL,
    error_code TEXT NULL,
    created_at DOUBLE PRECISION NOT NULL,
    started_at DOUBLE PRECISION NULL,
    completed_at DOUBLE PRECISION NULL,
    compute_ms DOUBLE PRECISION NULL,
    cancel_requested INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_detailed_species_jobs_status_created
    ON detailed_species_jobs (status, created_at);
CREATE INDEX IF NOT EXISTS idx_detailed_species_jobs_work_key
    ON detailed_species_jobs (work_key, status);
