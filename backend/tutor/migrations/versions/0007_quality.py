"""user-facing quality: document self-tests, sampled answer evaluations, ingest stats

Revision ID: 0007
Revises: 0006
"""

from alembic import op

from tutor.migration_utils import owner_rls

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE documents ADD COLUMN ingest_stats jsonb NOT NULL DEFAULT '{}';

        -- Self-test after each ingest: questions generated from the document, can retrieval find them?
        CREATE TABLE document_evals (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
          ingest_version int NOT NULL,
          questions jsonb NOT NULL DEFAULT '[]',   -- [{q, rank, found}] (no document text stored here)
          found int NOT NULL,
          total int NOT NULL,
          mrr real NOT NULL,
          method text NOT NULL,                     -- llm | heuristic
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX document_evals_doc ON document_evals (document_id, created_at DESC);

        -- RAGAS-style scores of real Tutor answers that used documents (sampled).
        CREATE TABLE answer_evals (
          message_id uuid PRIMARY KEY REFERENCES chat_messages(id) ON DELETE CASCADE,
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          document_ids uuid[] NOT NULL DEFAULT '{}',
          faithfulness real,
          answer_relevancy real,
          context_precision real,
          method text NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX answer_evals_user ON answer_evals (user_id, created_at DESC);
        """
    )
    owner_rls("document_evals")
    owner_rls("answer_evals")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS answer_evals, document_evals CASCADE")
    op.execute("ALTER TABLE documents DROP COLUMN IF EXISTS ingest_stats")
