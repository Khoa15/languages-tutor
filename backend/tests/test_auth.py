import pytest

from tests.conftest import PASSWORD, new_client


async def test_register_login_me(app, make_user):
    u = await make_user(level=None)
    r = await u.get("/api/v1/me")
    assert r.status_code == 200
    assert r.json()["email"] == u.email and r.json()["onboarding_completed"] is False
    # cookies are httpOnly session cookies; a fresh client can log in
    c = await new_client(app)
    r = await c.post("/api/v1/auth/login", json={"email": u.email.upper(), "password": PASSWORD},
                     headers={"X-CSRF-Token": c.cookies["csrf"]})  # fmt: skip
    assert r.status_code == 200, r.text
    assert (await c.get("/api/v1/me")).status_code == 200
    await c.aclose()


@pytest.mark.parametrize(
    "body,code",
    [
        ({"password": "short", "ai_consent": True}, "weak_password"),
        ({"password": "1234567890", "ai_consent": True}, "weak_password"),
        ({"password": "correct-horse-battery", "ai_consent": False}, "consent_required"),
    ],
)
async def test_register_validation(app, body, code):
    c = await new_client(app)
    r = await c.post("/api/v1/auth/register", json={"email": "x-validation@example.com", **body},
                     headers={"X-CSRF-Token": c.cookies["csrf"]})  # fmt: skip
    assert r.status_code == 422 and r.json()["error"]["code"] == code
    await c.aclose()


async def test_duplicate_email(app, make_user):
    u = await make_user(level=None)
    c = await new_client(app)
    r = await c.post("/api/v1/auth/register", json={"email": u.email, "password": PASSWORD, "ai_consent": True},
                     headers={"X-CSRF-Token": c.cookies["csrf"]})  # fmt: skip
    assert r.status_code == 409
    await c.aclose()


async def test_unauthenticated(client):
    r = await client.get("/api/v1/me")
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthorized"


async def test_csrf_required_and_origin_checked(make_user):
    u = await make_user()
    r = await u.http.patch("/api/v1/me/profile", json={"display_name": "x"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "csrf_failed"
    r = await u.patch(
        "/api/v1/me/profile", json={"display_name": "x"}, headers={"Origin": "https://evil.example"}
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "bad_origin"
    r = await u.patch(
        "/api/v1/me/profile", json={"display_name": "x"}, headers={"Origin": "http://testserver"}
    )
    assert r.status_code == 200


async def test_login_throttle(app, make_user, owner_sql):
    owner_sql("DELETE FROM auth_attempts")
    u = await make_user(level=None)
    c = await new_client(app)
    h = {"X-CSRF-Token": c.cookies["csrf"]}
    for _ in range(5):
        r = await c.post(
            "/api/v1/auth/login", json={"email": u.email, "password": "wrong-password-1"}, headers=h
        )
        assert r.status_code == 401
    r = await c.post("/api/v1/auth/login", json={"email": u.email, "password": PASSWORD}, headers=h)
    assert r.status_code == 429
    owner_sql("DELETE FROM auth_attempts")
    await c.aclose()


async def test_unknown_email_same_error(app):
    c = await new_client(app)
    r = await c.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": PASSWORD},
                     headers={"X-CSRF-Token": c.cookies["csrf"]})  # fmt: skip
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_credentials"
    await c.aclose()


async def test_refresh_rotation_and_reuse_detection(make_user):
    u = await make_user(level=None)
    old_rt = u.http.cookies["rt"]
    r = await u.post("/api/v1/auth/refresh")
    assert r.status_code == 200
    new_rt = u.http.cookies["rt"]
    assert new_rt != old_rt
    # replaying the old (rotated) token revokes the whole family
    u.http.cookies.set("rt", old_rt)
    r = await u.post("/api/v1/auth/refresh")
    assert r.status_code == 401
    u.http.cookies.set("rt", new_rt)
    r = await u.post("/api/v1/auth/refresh")
    assert r.status_code == 401


async def test_logout_revokes_refresh(make_user):
    u = await make_user(level=None)
    rt = u.http.cookies["rt"]
    assert (await u.post("/api/v1/auth/logout")).status_code == 204
    u.http.cookies.set("rt", rt)
    assert (await u.post("/api/v1/auth/refresh")).status_code == 401


async def test_delete_account(make_user, owner_sql):
    u = await make_user()
    assert (await u.delete("/api/v1/me")).status_code == 204
    assert owner_sql("SELECT count(*) FROM users WHERE id = %(id)s", {"id": u.id})[0][0] == 0
    assert owner_sql("SELECT count(*) FROM user_languages WHERE user_id = %(id)s", {"id": u.id})[0][0] == 0
