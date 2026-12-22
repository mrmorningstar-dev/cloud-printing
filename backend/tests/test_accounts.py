from .conftest import ORIGIN, PASSWORD, client, link_token


async def test_must_confirm_email_before_signing_in(mails):
    web = client(**ORIGIN)
    body = {"email": "New@Example.com", "password": PASSWORD, "name": "New"}
    assert (await web.post("/auth/register", json=body)).status_code == 202
    login = {"email": "new@example.com", "password": PASSWORD}
    r = await web.post("/auth/login", json=login)
    assert (r.status_code, r.json()["error"]["code"]) == (403, "email_not_verified")

    token = {"token": link_token(mails[0])}
    assert (await web.post("/auth/verify-email", json=token)).status_code == 204
    assert (await web.post("/auth/verify-email", json=token)).status_code == 400  # works once
    r = await web.post("/auth/login", json=login)
    assert r.status_code == 200
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert (await web.get("/auth/me")).json()["email"] == "new@example.com"


async def test_register_does_not_reveal_existing_accounts(owner, mails):
    web = client(**ORIGIN)
    body = {"email": "owner@example.com", "password": "another-password", "name": "X"}
    used = await web.post("/auth/register", json=body)
    fresh = await web.post("/auth/register", json=body | {"email": "fresh@example.com"})
    assert (used.status_code, used.json()) == (fresh.status_code, fresh.json())
    assert mails[-2][1] == "You already have an account"
    # The existing password still works.
    r = await web.post("/auth/login", json={"email": "owner@example.com", "password": PASSWORD})
    assert r.status_code == 200


async def test_wrong_logins_look_the_same_and_are_limited(owner):
    web = client(**ORIGIN)
    unknown = await web.post("/auth/login", json={"email": "no@example.com", "password": "x"})
    wrong = {"email": "owner@example.com", "password": "x"}
    assert (await web.post("/auth/login", json=wrong)).json() == unknown.json()
    codes = [(await web.post("/auth/login", json=wrong)).status_code for _ in range(12)]
    assert codes[0] == 401 and codes[-1] == 429


async def test_visitors_of_a_website_elsewhere_have_their_own_limits():
    async def sign_ups(secret: str, visitor: str) -> list[int]:
        web = client(**ORIGIN, **{"X-Proxy-Secret": secret, "X-Visitor-IP": visitor})
        body = {"email": "not-an-account@example.com", "password": PASSWORD, "name": "X"}
        return [(await web.post("/auth/register", json=body)).status_code for _ in range(11)]

    assert (await sign_ups("test-proxy-secret", "198.51.100.1"))[-1] == 429
    assert (await sign_ups("test-proxy-secret", "198.51.100.2"))[0] == 202
    # Without the right secret, a made-up address does not help.
    assert (await sign_ups("wrong", "198.51.100.3"))[-1] == 429
    assert (await sign_ups("wrong", "198.51.100.4"))[0] == 429


async def test_password_reset_signs_out_everywhere(owner, mails):
    web = client(**ORIGIN)
    await web.post("/auth/forgot-password", json={"email": "owner@example.com"})
    body = {"token": link_token(mails[-1]), "password": "brand-new-password"}
    # A reset link cannot be used for something else.
    r = await web.post("/auth/verify-email", json={"token": body["token"]})
    assert r.status_code == 400
    assert (await web.post("/auth/reset-password", json=body)).status_code == 204
    assert (await owner.get("/auth/me")).status_code == 401
    login = {"email": "owner@example.com", "password": "brand-new-password"}
    assert (await web.post("/auth/login", json=login)).status_code == 200


async def test_sessions_and_password_change(owner):
    second = client(**ORIGIN)
    login = {"email": "owner@example.com", "password": PASSWORD}
    await second.post("/auth/login", json=login)
    sessions = (await owner.get("/auth/sessions")).json()
    assert len(sessions) == 2 and sum(s["current"] for s in sessions) == 1

    body = {"current_password": "wrong", "new_password": "brand-new-password"}
    assert (await owner.post("/auth/change-password", json=body)).status_code == 400
    body["current_password"] = PASSWORD
    assert (await owner.post("/auth/change-password", json=body)).status_code == 204
    assert (await owner.get("/auth/me")).status_code == 200
    assert (await second.get("/auth/me")).status_code == 401

    assert (await owner.post("/auth/logout")).status_code == 204
    assert (await owner.get("/auth/me")).status_code == 401


async def test_cannot_end_someone_elses_session(owner, sign_up):
    other = await sign_up("other")
    session = (await owner.get("/auth/sessions")).json()[0]
    assert (await other.delete(f"/auth/sessions/{session['id']}")).status_code == 404


async def test_other_websites_cannot_make_changes(owner):
    for headers in ({"Origin": "https://evil.test"}, {"Origin": "null"}):
        r = await owner.post("/auth/logout", headers=headers)
        assert r.json()["error"]["code"] == "bad_origin"
    docs_page = {"Origin": "http://api.test"}
    r = await owner.post("/auth/change-password", headers=docs_page, json={})
    assert r.status_code == 422  # it got past the check
    del owner.headers["Origin"]
    assert (await owner.post("/auth/logout")).status_code == 403


async def test_validation_errors_do_not_repeat_the_password():
    r = await client(**ORIGIN).post(
        "/auth/register", json={"email": "bad", "password": "short-pw", "name": "x"}
    )
    assert r.status_code == 422 and "short-pw" not in r.text
