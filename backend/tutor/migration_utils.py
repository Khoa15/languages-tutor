"""Helpers shared by migrations (not a revision: file name starts with underscore)."""

from alembic import op


def owner_rls(table: str, column: str = "user_id") -> None:
    """Enable Row-Level Security: the app role only sees rows of app.user_id."""
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {table}_owner ON {table} "
        f"USING ({column} = app_user_id()) WITH CHECK ({column} = app_user_id())"
    )


def updated_at_trigger(table: str) -> None:
    op.execute(
        f"CREATE TRIGGER {table}_touch BEFORE UPDATE ON {table} "
        f"FOR EACH ROW EXECUTE FUNCTION touch_updated_at()"
    )
