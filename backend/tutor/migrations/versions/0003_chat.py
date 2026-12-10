"""chat sessions, messages, interactive cards, ratings, model usage

Revision ID: 0003
Revises: 0002
"""

from alembic import op

from tutor.migration_utils import owner_rls, updated_at_trigger

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

TS = "created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()"
LEVEL = "CHECK ({c} IN ('A1','A2','B1','B2','C1','C2'))"


def upgrade() -> None:
    op.execute(
        f"""
        -- chat_sessions.id is the LangGraph thread_id
        CREATE TABLE chat_sessions (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          language_code text NOT NULL DEFAULT 'en' REFERENCES languages(code),
          title text,
          roadmap_step_id uuid,
          last_message_at timestamptz,
          {TS}
        );
        CREATE INDEX chat_sessions_user ON chat_sessions (user_id, updated_at DESC);

        CREATE TABLE chat_messages (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          session_id uuid NOT NULL REFERENCES chat_sessions(id) ON DELETE CASCADE,
          role text NOT NULL CHECK (role IN ('user','assistant','event')),
          content text NOT NULL DEFAULT '',
          modality text NOT NULL DEFAULT 'text' CHECK (modality IN ('text','voice')),
          interrupted boolean NOT NULL DEFAULT false,
          cards jsonb NOT NULL DEFAULT '[]',
          tools jsonb NOT NULL DEFAULT '[]',
          {TS}
        );
        CREATE INDEX chat_messages_session ON chat_messages (session_id, created_at);

        CREATE TABLE conversations (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          session_id uuid REFERENCES chat_sessions(id) ON DELETE SET NULL,
          scenario text NOT NULL CHECK (scenario IN ('interview','meeting','pitch','free')),
          level text NOT NULL {LEVEL.format(c="level")},
          topic text NOT NULL,
          turns int NOT NULL DEFAULT 6,
          card jsonb NOT NULL,
          status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','finished')),
          summary text,
          finished_at timestamptz,
          {TS}
        );

        CREATE TABLE short_questions (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          session_id uuid REFERENCES chat_sessions(id) ON DELETE SET NULL,
          type text NOT NULL CHECK (type IN ('mcq','fill','short_answer')),
          skill text NOT NULL,
          level text NOT NULL {LEVEL.format(c="level")},
          topic text NOT NULL,
          prompt text NOT NULL,
          options jsonb,
          answer_key jsonb NOT NULL,   -- never sent to the client
          explanation text,
          {TS}
        );

        CREATE TABLE question_attempts (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          question_id uuid NOT NULL REFERENCES short_questions(id) ON DELETE CASCADE,
          answer text NOT NULL,
          correct boolean NOT NULL,
          feedback text,
          {TS}
        );

        CREATE TABLE message_ratings (
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          message_id uuid NOT NULL REFERENCES chat_messages(id) ON DELETE CASCADE,
          rating smallint NOT NULL CHECK (rating IN (-1, 1)),
          comment text,
          {TS},
          PRIMARY KEY (message_id)
        );

        CREATE TABLE model_usage (
          id bigserial PRIMARY KEY,
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          kind text NOT NULL,          -- chat | cheap | embedding | stt | tts
          provider text NOT NULL,
          model text NOT NULL,
          input_tokens int NOT NULL DEFAULT 0,
          output_tokens int NOT NULL DEFAULT 0,
          audio_seconds real NOT NULL DEFAULT 0,
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX model_usage_user_day ON model_usage (user_id, created_at);
        """
    )
    for t in (
        "chat_sessions",
        "chat_messages",
        "conversations",
        "short_questions",
        "question_attempts",
        "message_ratings",
    ):
        owner_rls(t)
        updated_at_trigger(t)
    owner_rls("model_usage")
    op.execute("GRANT USAGE, SELECT ON SEQUENCE model_usage_id_seq TO tutor_app")


def downgrade() -> None:
    for t in ("model_usage", "message_ratings", "question_attempts", "short_questions", "conversations",
              "chat_messages", "chat_sessions"):  # fmt: skip
        op.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
