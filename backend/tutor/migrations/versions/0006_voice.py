"""voice sessions (metrics only: raw audio is never stored)

Revision ID: 0006
Revises: 0005
"""

from alembic import op

from tutor.migration_utils import owner_rls

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE voice_sessions (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          chat_session_id uuid NOT NULL REFERENCES chat_sessions(id) ON DELETE CASCADE,
          started_at timestamptz NOT NULL DEFAULT now(),
          ended_at timestamptz,
          utterances int NOT NULL DEFAULT 0,
          barge_ins int NOT NULL DEFAULT 0,
          audio_in_seconds real NOT NULL DEFAULT 0,
          stt_ms_avg int,
          first_token_ms_avg int,
          first_audio_ms_avg int
        );
        CREATE INDEX voice_sessions_user ON voice_sessions (user_id, started_at DESC);
        """
    )
    owner_rls("voice_sessions")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS voice_sessions CASCADE")
