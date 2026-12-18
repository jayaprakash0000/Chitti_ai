from conftest import new_client, new_conv


async def test_requires_login_and_csrf_header(api):
    async with new_client() as anon:
        assert (await anon.get("/api/memories")).status_code == 401
        r = await anon.post("/api/auth/login", json={"email": "a@b.co", "password": "x" * 12}, headers={"X-Chitti": ""})
        assert r.status_code == 403


async def test_logout_and_wrong_password(api):
    email = (await api.get("/api/auth/me")).json()["email"]
    await api.post("/api/auth/logout")
    assert (await api.get("/api/auth/me")).status_code == 401
    assert (await api.post("/api/auth/login", json={"email": email, "password": "wrong password"})).status_code == 401
    assert (await api.post("/api/auth/login", json={"email": email, "password": "correct horse 1"})).status_code == 200


async def test_users_are_isolated(make_user):
    a, b = await make_user(), await make_user()
    cid = await new_conv(a)
    mid = (await a.post("/api/memories", json={"content": "likes tea"})).json()["id"]
    assert (await b.get(f"/api/conversations/{cid}/messages")).status_code == 404
    assert (await b.delete(f"/api/memories/{mid}")).status_code == 404
    assert (await b.get("/api/memories")).json() == []


async def test_export_and_delete_account(api):
    await api.post("/api/memories", json={"content": "likes tea"})
    assert (await api.get("/api/account/export")).json()["memories"][0]["content"] == "likes tea"
    assert (await api.post("/api/account/delete", json={"password": "nope"})).status_code == 403
    assert (await api.post("/api/account/delete", json={"password": "correct horse 1"})).status_code == 200
    assert (await api.get("/api/auth/me")).status_code == 401
