"""IELTS Writing Task 1: chart tasks (spec kept per user and chat session) and assessed answers

Revision ID: 0008
Revises: 0007
"""

from alembic import op

from tutor.migration_utils import owner_rls, updated_at_trigger

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE ielts_task1_tasks (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          session_id uuid REFERENCES chat_sessions(id) ON DELETE SET NULL,
          chart_type text NOT NULL CHECK (chart_type IN ('line','bar','pie','table','mixed','process','map')),
          level text NOT NULL CHECK (level IN ('A1','A2','B1','B2','C1','C2')),
          topic text NOT NULL,
          prompt text NOT NULL,          -- "The graph below shows ..." (IELTS wording)
          spec jsonb NOT NULL,           -- chart spec v1: rendered by the UI AND used for grading
          source text NOT NULL CHECK (source IN ('ai','bank')),
          created_at timestamptz NOT NULL DEFAULT now(),
          updated_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ielts_task1_tasks_session ON ielts_task1_tasks (session_id, created_at DESC);
        CREATE INDEX ielts_task1_tasks_user ON ielts_task1_tasks (user_id, created_at DESC);

        CREATE TABLE ielts_task1_submissions (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          task_id uuid NOT NULL REFERENCES ielts_task1_tasks(id) ON DELETE CASCADE,
          essay text NOT NULL,
          word_count int NOT NULL,
          overall real NOT NULL,
          result jsonb NOT NULL,         -- 4 criterion bands + feedback, features covered/missed, figures check
          created_at timestamptz NOT NULL DEFAULT now(),
          updated_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ielts_task1_submissions_task ON ielts_task1_submissions (task_id, created_at DESC);
        """
    )
    for t in ("ielts_task1_tasks", "ielts_task1_submissions"):
        owner_rls(t)
        updated_at_trigger(t)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS ielts_task1_submissions, ielts_task1_tasks CASCADE")
