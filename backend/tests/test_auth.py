def test_login_and_me(client, auth):
    r = client.get("/api/auth/me", headers=auth)
    assert r.status_code == 200
    assert r.json()["full_name"] == "Анна"


def test_login_email_case_insensitive(client):
    r = client.post("/api/auth/login", json={"email": " Anna@Example.com ", "password": "secret123"})
    assert r.status_code == 200


def test_wrong_password(client):
    r = client.post("/api/auth/login", json={"email": "anna@example.com", "password": "nope"})
    assert r.status_code == 401


def test_inactive_user_cannot_login(client):
    r = client.post("/api/auth/login", json={"email": "old@example.com", "password": "secret123"})
    assert r.status_code == 401


def test_catalog_requires_login(client):
    assert client.get("/api/catalog/search", params={"q": "CM107"}).status_code == 401
    bad = {"Authorization": "Bearer garbage"}
    assert client.get("/api/catalog/search", params={"q": "CM107"}, headers=bad).status_code == 401
