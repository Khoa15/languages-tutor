"""roadmap snapshots, feedback, Planner outbox, processed webhook events, generic jobs

Revision ID: 0004
Revises: 0003
"""

from alembic import op

from tutor.migration_utils import owner_rls, updated_at_trigger

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

TS = "created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()"


def upgrade() -> None:
    op.execute(
        f"""
        -- Tutor's copy of the roadmap: Tutor keeps teaching from it if the Planner is down.
        CREATE TABLE roadmap_snapshots (
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          language_code text NOT NULL,
          status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','ready','failed')),
          job_id uuid,
          version int,
          roadmap jsonb,
          next_step jsonb,
          error text,
          fetched_at timestamptz,
          {TS},
          PRIMARY KEY (user_id, language_code)
        );

        CREATE TABLE user_feedback (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          language_code text NOT NULL DEFAULT 'en',
          session_id uuid REFERENCES chat_sessions(id) ON DELETE SET NULL,
          category text NOT NULL CHECK (category IN ('pace','difficulty','topic','goal','other')),
          message text NOT NULL,
          step_id uuid,
          status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','sent','applied','dismissed')),
          resolution text,
          {TS}
        );

        -- Outbox to the Planner: written in the same transaction as the business change.
        -- System table read by the dispatcher for all users (no RLS); no FK to users so that
        -- learner.deleted still goes out after the account rows are gone.
        CREATE TABLE planner_outbox (
          id bigserial PRIMARY KEY,
          event_id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL,
          event_type text NOT NULL,
          payload jsonb NOT NULL DEFAULT '{{}}',
          attempts int NOT NULL DEFAULT 0,
          next_attempt_at timestamptz NOT NULL DEFAULT now(),
          sent_at timestamptz,
          error text,
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX planner_outbox_pending ON planner_outbox (user_id, id) WHERE sent_at IS NULL;

        CREATE TABLE processed_events (
          event_id uuid PRIMARY KEY,
          source text NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now()
        );

        -- Generic background jobs (ingest, vector_sync, cleanup...): SELECT ... FOR UPDATE SKIP LOCKED.
        CREATE TABLE jobs (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          type text NOT NULL,
          owner_user_id uuid,
          payload jsonb NOT NULL DEFAULT '{{}}',
          status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','done','failed')),
          attempts int NOT NULL DEFAULT 0,
          next_attempt_at timestamptz NOT NULL DEFAULT now(),
          heartbeat_at timestamptz,
          checkpoint jsonb,
          error text,
          {TS}
        );
        CREATE INDEX jobs_ready ON jobs (status, next_attempt_at);
        """
    )
    for t in ("roadmap_snapshots", "user_feedback"):
        owner_rls(t)
        updated_at_trigger(t)
    updated_at_trigger("jobs")
    op.execute("GRANT USAGE, SELECT ON SEQUENCE planner_outbox_id_seq TO tutor_app")


def downgrade() -> None:
    for t in ("jobs", "processed_events", "planner_outbox", "user_feedback", "roadmap_snapshots"):
        op.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
