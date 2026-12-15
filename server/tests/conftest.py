"""测试夹具：每个用例使用独立的临时 SQLite 库，不碰真实 ledger.db。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.db as db_mod
from app.routers import imports as imports_mod


@pytest.fixture()
def env(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(db_mod, "engine", engine)
    monkeypatch.setattr(db_mod, "SessionLocal", factory)
    monkeypatch.setattr(imports_mod, "_RECOGNIZER", None)

    from app.main import create_app

    with TestClient(create_app()) as client:
        yield client, factory
    engine.dispose()


@pytest.fixture()
def client(env):
    return env[0]


@pytest.fixture()
def sessions(env):
    return env[1]
