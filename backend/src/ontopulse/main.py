"""FastAPI application entrypoint for onto-pulse."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from ontopulse import __version__
from ontopulse.api import (
    curation,
    governance,
    jobs,
    mining,
    namespaces,
    ontologies,
    playbooks,
    retrieval,
    runtimes,
    sources,
    system,
)
from ontopulse.core.auth import OptionalAdminTokenMiddleware
from ontopulse.core.config import get_settings
from ontopulse.core.database import dispose_engine, get_engine
from ontopulse.core.logging import configure_logging


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    if s.env == "production" and (
        not s.admin_token.strip()
        or len(s.secret_key) < 32
        or s.secret_key.startswith(("dev-secret", "change-me"))
    ):
        raise RuntimeError("生产模式需设置独立的 ONTOPULSE_ADMIN_TOKEN 和 ONTOPULSE_SECRET_KEY")
    configure_logging()
    yield
    await dispose_engine()


def create_app() -> FastAPI:
    app = FastAPI(
        title="onto-pulse API",
        version=__version__,
        description=(
            "Local-first open-source enterprise ontology graph platform with Bring-Your-Own-Agent Runtime, "
            "Human-Agent Co-Curation, Multi-Protocol Experience Fast-Path, Progressive CLI/MCP, and AST SQL Firewall."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(OptionalAdminTokenMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[]
        if get_settings().env == "production"
        else ["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", tags=["system"])
    async def health() -> dict[str, str]:
        engine = get_engine()
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return {"status": "ok", "version": __version__}

    from ontopulse.api.identity import router as identity

    app.include_router(identity)
    app.include_router(system.router)
    app.include_router(namespaces.router)
    app.include_router(sources.router)
    app.include_router(ontologies.router)
    app.include_router(ontologies.live_graph_router)
    app.include_router(mining.router)
    app.include_router(curation.router)
    app.include_router(retrieval.router)
    app.include_router(playbooks.router)
    app.include_router(governance.router)
    app.include_router(runtimes.router)
    app.include_router(jobs.router)
    return app


app = create_app()


def run_api() -> None:
    uvicorn.run("ontopulse.main:app", host="0.0.0.0", port=8000, reload=False)
