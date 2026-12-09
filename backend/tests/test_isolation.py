"""Isolation tests (block merge): RLS at the DB layer and IDOR at the API layer."""

import psycopg

from tests.conftest import app_dsn


def _as_app_user(user_id: str | None, sql: str, params: dict | None = None):
    with psycopg.connect(app_dsn()) as conn:
        if user_id:
            conn.execute("SELECT set_config('app.user_id', %s, true)", (user_id,))
        return conn.execute(sql, params or {}).fetchall()


async def test_rls_hides_other_users_rows(make_user):
    a, b = await make_user(), await make_user()
    await b.post("/api/v1/me/goals", json={"title": "B secret goal canary-7f3a"})
    rows = _as_app_user(a.id, "SELECT title FROM learning_goals")
    assert all("canary-7f3a" not in r[0] for r in rows)
    rows = _as_app_user(b.id, "SELECT title FROM learning_goals")
    assert any("canary-7f3a" in r[0] for r in rows)
    # no user context at all -> nothing visible
    assert _as_app_user(None, "SELECT count(*) FROM learning_goals")[0][0] == 0
    assert _as_app_user(None, "SELECT count(*) FROM users")[0][0] == 0
    # A cannot write rows for B
    try:
        _as_app_user(a.id, "INSERT INTO learning_goals (user_id, title) VALUES (%(b)s, 'x')", {"b": b.id})
        raise AssertionError("insert for another user must fail")
    except psycopg.errors.InsufficientPrivilege:
        pass


def test_app_role_cannot_bypass_rls():
    row = _as_app_user(None, "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")[0]
    assert row == (False, False)


async def test_idor_goals_return_404(make_user):
    a, b = await make_user(), await make_user()
    goal = (await b.post("/api/v1/me/goals", json={"title": "B goal"})).json()
    gid = goal["id"]
    assert (await a.patch(f"/api/v1/me/goals/{gid}", json={"title": "hacked"})).status_code == 404
    assert (await a.delete(f"/api/v1/me/goals/{gid}")).status_code == 404
    assert all(g["id"] != gid for g in (await a.get("/api/v1/me/goals")).json())
    assert (await b.get("/api/v1/me/goals")).json()[0]["title"] == "B goal"


async def test_idor_placement_test_returns_404(make_user):
    a, b = await make_user(), await make_user()
    t = (await b.post("/api/v1/me/placement-tests", json={"self_level": "B1"})).json()
    assert (await a.get(f"/api/v1/me/placement-tests/{t['id']}")).status_code == 404
    r = await a.post(f"/api/v1/me/placement-tests/{t['id']}/answers", json={"index": 0, "answer": 0})
    assert r.status_code == 404
