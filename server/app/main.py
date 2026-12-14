"""FastAPI 装配入口（表现层）。"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.db import init_db
from app.routers import (
    audits,
    auth,
    books,
    goals,
    imports,
    notifications,
    query,
    records,
    settlements,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


def create_app() -> FastAPI:
    """创建应用。路由按 component.puml 的业务模块挂载。"""
    app = FastAPI(  # pylint: disable=redefined-outer-name
        title="共享记账后端", version="0.1.0", lifespan=lifespan
    )
    app.include_router(auth.router)
    app.include_router(books.router)
    app.include_router(records.router)
    app.include_router(query.router)
    app.include_router(settlements.router)
    app.include_router(imports.router)
    app.include_router(goals.router)
    app.include_router(audits.router)
    app.include_router(notifications.router)

    @app.get("/health", tags=["ops"])
    def health() -> dict:
        return {"ok": True}

    return app


app = create_app()
