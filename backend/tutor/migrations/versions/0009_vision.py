"""per-user Vision LLM settings (read images in documents)

Revision ID: 0009
Revises: 0008
"""

from alembic import op

from tutor.migration_utils import owner_rls, updated_at_trigger

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE user_vision_settings (
          user_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
          enabled boolean NOT NULL DEFAULT true,
          provider text NOT NULL DEFAULT 'local'
            CHECK (provider IN ('local', 'openrouter', 'openai', 'nim')),
          model text CHECK (model IS NULL OR length(model) <= 120),   -- NULL: server default for the provider
          local_endpoint text,                                          -- must be in VISION_LOCAL_ENDPOINTS
          api_key_enc bytea,                                            -- AES-GCM, user id as AAD; never returned
          api_key_hint text,
          cloud_consent_at timestamptz,                                 -- required before any cloud call
          created_at timestamptz NOT NULL DEFAULT now(),
          updated_at timestamptz NOT NULL DEFAULT now()
        );
        """
    )
    owner_rls("user_vision_settings")
    updated_at_trigger("user_vision_settings")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS user_vision_settings CASCADE")
