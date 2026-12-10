"""learners, roadmaps and versions, progress, feedback, curriculum, jobs, webhook outbox

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TS = "created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE learners (
          user_id uuid NOT NULL,
          language text NOT NULL DEFAULT 'en',
          snapshot jsonb NOT NULL,
          {TS},
          PRIMARY KEY (user_id, language)
        );

        CREATE TABLE roadmaps (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL,
          language text NOT NULL DEFAULT 'en',
          active_version int,
          {TS},
          UNIQUE (user_id, language)
        );

        CREATE TABLE roadmap_versions (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          roadmap_id uuid NOT NULL REFERENCES roadmaps(id) ON DELETE CASCADE,
          user_id uuid NOT NULL,
          version int NOT NULL,
          base_version int,
          trigger text NOT NULL CHECK (trigger IN ('initial','feedback','progress','profile')),
          reason text NOT NULL,
          rationale text NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now(),
          UNIQUE (roadmap_id, version)
        );

        CREATE TABLE milestones (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          version_id uuid NOT NULL REFERENCES roadmap_versions(id) ON DELETE CASCADE,
          user_id uuid NOT NULL,
          idx int NOT NULL,
          title text NOT NULL,
          target_level text NOT NULL,
          due_date date,
          criteria text
        );

        CREATE TABLE roadmap_steps (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          milestone_id uuid NOT NULL REFERENCES milestones(id) ON DELETE CASCADE,
          version_id uuid NOT NULL REFERENCES roadmap_versions(id) ON DELETE CASCADE,
          user_id uuid NOT NULL,
          idx int NOT NULL,
          skill text NOT NULL,
          topic text NOT NULL,
          level text NOT NULL,
          activity text NOT NULL CHECK (activity IN ('lesson','conversation','quiz','reading')),
          scenario text,
          objectives jsonb NOT NULL DEFAULT '[]',
          status text NOT NULL DEFAULT 'todo' CHECK (status IN ('todo','in_progress','done')),
          carried_from uuid
        );
        CREATE INDEX roadmap_steps_version ON roadmap_steps (version_id, idx);

        CREATE TABLE progress_events (
          event_id uuid PRIMARY KEY,           -- dedup key from Tutor's outbox
          user_id uuid NOT NULL,
          language text NOT NULL DEFAULT 'en',
          type text NOT NULL,
          step_id uuid,
          data jsonb NOT NULL DEFAULT '{{}}',
          occurred_at timestamptz NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX progress_events_user ON progress_events (user_id, occurred_at);

        CREATE TABLE feedback (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          external_id uuid NOT NULL UNIQUE,    -- Tutor's user_feedback.id
          user_id uuid NOT NULL,
          language text NOT NULL DEFAULT 'en',
          category text NOT NULL,
          message text NOT NULL,
          step_id uuid,
          status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','applied','dismissed')),
          resolution text,
          {TS}
        );

        CREATE TABLE curriculum_docs (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          language text NOT NULL,
          source text NOT NULL,
          content_hash text NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now(),
          UNIQUE (language, source)
        );
        CREATE TABLE curriculum_chunks (
          id uuid PRIMARY KEY,
          doc_id uuid NOT NULL REFERENCES curriculum_docs(id) ON DELETE CASCADE,
          level text,
          skill text,
          kind text NOT NULL,
          content text NOT NULL
        );

        -- Job queue (SELECT ... FOR UPDATE SKIP LOCKED); at most one running job per user.
        CREATE TABLE planner_jobs (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          type text NOT NULL CHECK (type IN ('roadmap_create','roadmap_revise')),
          user_id uuid NOT NULL,
          language text NOT NULL DEFAULT 'en',
          payload jsonb NOT NULL DEFAULT '{{}}',
          idempotency_key text UNIQUE,
          status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','done','failed')),
          attempts int NOT NULL DEFAULT 0,
          next_attempt_at timestamptz NOT NULL DEFAULT now(),
          heartbeat_at timestamptz,
          error text,
          result_version int,
          {TS}
        );
        CREATE INDEX planner_jobs_ready ON planner_jobs (status, next_attempt_at);
        CREATE UNIQUE INDEX planner_jobs_one_running ON planner_jobs (user_id) WHERE status = 'running';

        CREATE TABLE webhook_outbox (
          event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL,
          event_type text NOT NULL,
          payload jsonb NOT NULL,
          attempts int NOT NULL DEFAULT 0,
          next_attempt_at timestamptz NOT NULL DEFAULT now(),
          sent_at timestamptz,
          error text,
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX webhook_outbox_pending ON webhook_outbox (next_attempt_at) WHERE sent_at IS NULL;
        """
    )


def downgrade() -> None:
    for t in ("webhook_outbox", "planner_jobs", "curriculum_chunks", "curriculum_docs", "feedback",
              "progress_events", "roadmap_steps", "milestones", "roadmap_versions", "roadmaps", "learners"):  # fmt: skip
        op.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
