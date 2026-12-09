"""documents, chunked uploads, chunks (text only: vectors live in Qdrant), knowledge, rag traces

Revision ID: 0005
Revises: 0004
"""

from alembic import op

from tutor.migration_utils import owner_rls, updated_at_trigger

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

TS = "created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE documents (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          kind text NOT NULL DEFAULT 'personal' CHECK (kind IN ('personal','knowledge')),
          title text NOT NULL,
          filename text NOT NULL,
          ext text NOT NULL CHECK (ext IN ('pdf','docx','txt','md')),
          mime text,
          size_bytes bigint NOT NULL CHECK (size_bytes > 0 AND size_bytes <= 524288000),
          sha256 text,
          status text NOT NULL DEFAULT 'uploading'
            CHECK (status IN ('uploading','uploaded','processing','ready','failed','deleting')),
          stage text,
          progress int NOT NULL DEFAULT 0,
          error_code text,
          error_message text,
          current_version int,            -- ingest_version served to search
          ingest_version int NOT NULL DEFAULT 0,
          chunk_count int NOT NULL DEFAULT 0,
          tutor_enabled boolean NOT NULL DEFAULT true,
          required boolean NOT NULL DEFAULT false,
          language text,
          level text CHECK (level IS NULL OR level IN ('A1','A2','B1','B2','C1','C2')),
          doc_type text,
          topics text[] NOT NULL DEFAULT '{{}}',
          user_labels jsonb NOT NULL DEFAULT '{{}}',   -- values the user set always win
          {TS}
        );
        CREATE INDEX documents_user ON documents (user_id, created_at DESC);
        CREATE INDEX documents_sha ON documents (user_id, sha256);

        CREATE TABLE document_uploads (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
          total_size bigint NOT NULL,
          part_size int NOT NULL,
          total_parts int NOT NULL,
          received_parts int[] NOT NULL DEFAULT '{{}}',
          status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','completed','expired')),
          expires_at timestamptz NOT NULL DEFAULT now() + interval '24 hours',
          {TS}
        );

        CREATE TABLE document_chunks (
          id uuid PRIMARY KEY,             -- = Qdrant point id = uuid5(document_id, ingest_version, seq)
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
          ingest_version int NOT NULL,
          seq int NOT NULL,
          content text NOT NULL,
          section text,
          page int,
          token_count int NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now(),
          UNIQUE (document_id, ingest_version, seq)
        );

        CREATE TABLE knowledge_contexts (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          kind text NOT NULL CHECK (kind IN ('style','role','rule','required_doc')),
          title text NOT NULL,
          content text NOT NULL DEFAULT '',
          document_id uuid REFERENCES documents(id) ON DELETE CASCADE,
          enabled boolean NOT NULL DEFAULT true,
          {TS}
        );

        CREATE TABLE rag_traces (
          id bigserial PRIMARY KEY,
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          session_id uuid,
          query text NOT NULL,
          chunk_ids uuid[] NOT NULL DEFAULT '{{}}',
          scores real[] NOT NULL DEFAULT '{{}}',
          latency_ms int NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX rag_traces_created ON rag_traces (created_at);
        """
    )
    for t in ("documents", "document_uploads", "knowledge_contexts"):
        owner_rls(t)
        updated_at_trigger(t)
    owner_rls("document_chunks")
    owner_rls("rag_traces")
    op.execute("GRANT USAGE, SELECT ON SEQUENCE rag_traces_id_seq TO tutor_app")
    # Retention jobs run without a user context: narrow SECURITY DEFINER helpers.
    op.execute(
        """
        CREATE FUNCTION cleanup_expired_uploads() RETURNS TABLE (user_id uuid, document_id uuid)
        LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
          DELETE FROM documents d USING document_uploads u
          WHERE u.document_id = d.id AND u.status = 'open' AND u.expires_at < now() AND d.status = 'uploading'
          RETURNING d.user_id, d.id
        $$;
        CREATE FUNCTION cleanup_old_traces(days int) RETURNS bigint
        LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
          WITH d AS (DELETE FROM rag_traces WHERE created_at < now() - make_interval(days => days) RETURNING 1)
          SELECT count(*) FROM d
        $$;
        CREATE FUNCTION ready_documents_for_reconcile() RETURNS TABLE (user_id uuid, document_id uuid)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
          SELECT user_id, id FROM documents WHERE status = 'ready'
        $$;
        REVOKE ALL ON FUNCTION cleanup_expired_uploads() FROM PUBLIC;
        REVOKE ALL ON FUNCTION cleanup_old_traces(int) FROM PUBLIC;
        REVOKE ALL ON FUNCTION ready_documents_for_reconcile() FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION cleanup_expired_uploads() TO tutor_app;
        GRANT EXECUTE ON FUNCTION cleanup_old_traces(int) TO tutor_app;
        GRANT EXECUTE ON FUNCTION ready_documents_for_reconcile() TO tutor_app;
        """
    )


def downgrade() -> None:
    for t in ("rag_traces", "knowledge_contexts", "document_chunks", "document_uploads", "documents"):
        op.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
