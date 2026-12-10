"""accounts, profiles, levels, goals, placement tests, voice settings

Revision ID: 0002
Revises: 0001
"""

from alembic import op

from tutor.migration_utils import owner_rls, updated_at_trigger

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TS = "created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()"


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION touch_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN NEW.updated_at = now(); RETURN NEW; END $$;
        """
    )
    op.execute(
        f"""
        CREATE TABLE users (
          id uuid PRIMARY KEY,
          email text NOT NULL,
          password_hash text NOT NULL,
          status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','locked','deleting')),
          ai_consent_at timestamptz,
          {TS}
        );
        CREATE UNIQUE INDEX users_email_key ON users (lower(email));
        """
    )
    owner_rls("users", "id")
    updated_at_trigger("users")
    # Login needs email -> user before any identity exists: a narrow SECURITY DEFINER lookup
    # returning only what password verification needs.
    op.execute(
        """
        CREATE FUNCTION auth_lookup_user(p_email text)
        RETURNS TABLE (id uuid, password_hash text, status text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
          SELECT id, password_hash, status FROM users WHERE lower(email) = lower(p_email)
        $$;
        CREATE FUNCTION auth_email_exists(p_email text) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
          SELECT EXISTS (SELECT 1 FROM users WHERE lower(email) = lower(p_email))
        $$;
        REVOKE ALL ON FUNCTION auth_lookup_user(text) FROM PUBLIC;
        REVOKE ALL ON FUNCTION auth_email_exists(text) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION auth_lookup_user(text) TO tutor_app;
        GRANT EXECUTE ON FUNCTION auth_email_exists(text) TO tutor_app;
        """
    )
    op.execute(
        f"""
        CREATE TABLE refresh_tokens (
          id uuid PRIMARY KEY,
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          family_id uuid NOT NULL,
          token_hash text NOT NULL,
          expires_at timestamptz NOT NULL,
          revoked_at timestamptz,
          replaced_by uuid,
          {TS}
        );
        CREATE INDEX refresh_tokens_family ON refresh_tokens (family_id);
        """
    )
    owner_rls("refresh_tokens")
    # System table (no personal content): IP and a hash of the email.
    op.execute(
        """
        CREATE TABLE auth_attempts (
          id bigserial PRIMARY KEY,
          kind text NOT NULL,
          ip text NOT NULL,
          email_hash text,
          success boolean NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX auth_attempts_ip ON auth_attempts (ip, created_at);
        CREATE INDEX auth_attempts_email ON auth_attempts (email_hash, created_at);
        """
    )
    op.execute(
        """
        CREATE TABLE languages (code text PRIMARY KEY, name text NOT NULL, enabled boolean NOT NULL DEFAULT true);
        INSERT INTO languages (code, name) VALUES ('en', 'English');
        """
    )
    op.execute(
        f"""
        CREATE TABLE user_profiles (
          user_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
          display_name text,
          native_language text NOT NULL DEFAULT 'vi',
          interests text[] NOT NULL DEFAULT '{{}}',
          sessions_per_week int NOT NULL DEFAULT 3 CHECK (sessions_per_week BETWEEN 1 AND 14),
          minutes_per_session int NOT NULL DEFAULT 30 CHECK (minutes_per_session BETWEEN 5 AND 240),
          onboarding_completed_at timestamptz,
          {TS}
        );
        CREATE TABLE user_languages (
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          language_code text NOT NULL REFERENCES languages(code),
          self_level text CHECK (self_level IN ('A1','A2','B1','B2','C1','C2')),
          test_level text CHECK (test_level IN ('A1','A2','B1','B2','C1','C2')),
          level text NOT NULL CHECK (level IN ('A1','A2','B1','B2','C1','C2')),
          is_active boolean NOT NULL DEFAULT true,
          {TS},
          PRIMARY KEY (user_id, language_code)
        );
        CREATE TABLE learning_goals (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          language_code text NOT NULL DEFAULT 'en' REFERENCES languages(code),
          title text NOT NULL,
          description text,
          target_level text CHECK (target_level IN ('A1','A2','B1','B2','C1','C2')),
          deadline date,
          status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','achieved','dropped')),
          {TS}
        );
        CREATE INDEX learning_goals_user ON learning_goals (user_id);
        CREATE TABLE placement_tests (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          language_code text NOT NULL REFERENCES languages(code),
          self_level text NOT NULL,
          status text NOT NULL DEFAULT 'in_progress' CHECK (status IN ('in_progress','completed','abandoned')),
          items jsonb NOT NULL DEFAULT '[]',
          result_level text,
          final_level text,
          completed_at timestamptz,
          {TS}
        );
        CREATE INDEX placement_tests_user ON placement_tests (user_id, created_at DESC);
        CREATE TABLE voice_settings (
          user_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
          voice text NOT NULL DEFAULT 'alloy',
          speed real NOT NULL DEFAULT 1.0 CHECK (speed BETWEEN 0.5 AND 2.0),
          autoplay boolean NOT NULL DEFAULT true,
          {TS}
        );
        """
    )
    for t in ("user_profiles", "user_languages", "learning_goals", "placement_tests", "voice_settings"):
        owner_rls(t)
        updated_at_trigger(t)


def downgrade() -> None:
    for t in (
        "voice_settings", "placement_tests", "learning_goals", "user_languages", "user_profiles",
        "languages", "auth_attempts", "refresh_tokens", "users",
    ):  # fmt: skip
        op.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
    op.execute(
        "DROP FUNCTION IF EXISTS auth_lookup_user(text); DROP FUNCTION IF EXISTS auth_email_exists(text)"
    )
