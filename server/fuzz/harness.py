"""模糊测试公共部分：独立的临时数据库 + 一个已登录用户和一个账本。

“崩溃”的判定：请求抛出了 HTTPException 以外的异常（线上就是 500），
或者违反了我们写下的性质（比如时间没换算成北京时间）。
每找到一个崩溃，就把输入写进 fuzz/crashes/，Hypothesis 缩小样例时会反复覆盖，
所以最后留下的是最小的那个输入。
"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # 让 repro.py 单独运行时也能 import app

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.db as db_mod  # pylint: disable=wrong-import-position

CRASH_DIR = Path(__file__).parent / "crashes"


def make_client() -> tuple[TestClient, dict, int]:
    tmp = tempfile.mkdtemp(prefix="ledger-fuzz-")
    engine = create_engine(f"sqlite:///{tmp}/fuzz.db", connect_args={"check_same_thread": False})
    db_mod.engine = engine
    db_mod.SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    from app.main import create_app  # pylint: disable=import-outside-toplevel

    client = TestClient(create_app())
    client.__enter__()  # 触发 lifespan 建表
    token = client.post(
        "/users/register", json={"username": "fuzzer", "password": "pw-123456"}
    ).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    book = client.post("/books", json={"name": "fuzz"}, headers=headers).json()["id"]
    return client, headers, book


def record_crash(target: str, request: dict, exc: BaseException) -> None:
    """按 目标 + 异常类型 + 出错位置 归类，同一类只保留最后（最小）的输入。"""
    tb = traceback.extract_tb(exc.__traceback__)
    where = next(
        (f"{Path(f.filename).name}:{f.lineno}" for f in reversed(tb) if "/app/" in f.filename),
        "?",
    )
    kind = f"{target}|{type(exc).__name__}|{where}"
    name = f"{target}-{type(exc).__name__}-{hashlib.md5(kind.encode()).hexdigest()[:6]}.json"
    CRASH_DIR.mkdir(exist_ok=True)
    (CRASH_DIR / name).write_text(
        json.dumps(
            {"target": target, "request": request, "exception": repr(exc), "where": where},
            ensure_ascii=False,
            indent=2,
            default=str,
        )
        + "\n"
    )
