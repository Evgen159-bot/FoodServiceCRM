"""Тесты идут на SQLite в памяти, PostgreSQL не нужен.
Чтобы прогнать на PostgreSQL: TEST_DATABASE_URL=postgresql+psycopg://crm:crm@localhost:5432/crm_test pytest
"""

import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ.setdefault("SECRET_KEY", "test-secret-key-0123456789abcdef0123456789")

from app.db import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import User  # noqa: E402
from app.seed import seed_demo  # noqa: E402
from app.security import hash_password  # noqa: E402

URL = os.environ.get("TEST_DATABASE_URL", "sqlite://")


@pytest.fixture()
def db():
    if URL.startswith("sqlite"):
        engine = create_engine(URL, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    else:
        engine = create_engine(URL)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    with Session() as session:
        session.add(User(email="anna@example.com", full_name="Анна", password_hash=hash_password("secret123")))
        session.add(User(email="old@example.com", full_name="Уволен", is_active=False,
                         password_hash=hash_password("secret123")))
        session.commit()
        seed_demo(session)
        yield session
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture()
def client(db):
    app.dependency_overrides[get_db] = lambda: db
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture()
def auth(client):
    r = client.post("/api/auth/login", json={"email": "anna@example.com", "password": "secret123"})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}
