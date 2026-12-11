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
    retrieval,
    runtimes,
    sources,
    system,
)
from ontopulse.core.auth import OptionalAdminTokenMiddleware
from ontopulse.core.database import dispose_engine, get_engine
from ontopulse.core.logging import configure_logging


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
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
        allow_origins=["*"],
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

    app.include_router(system.router)
    app.include_router(namespaces.router)
    app.include_router(sources.router)
    app.include_router(ontologies.router)
    app.include_router(ontologies.live_graph_router)
    app.include_router(mining.router)
    app.include_router(curation.router)
    app.include_router(retrieval.router)
    app.include_router(governance.router)
    app.include_router(runtimes.router)
    app.include_router(jobs.router)
    return app


app = create_app()


def run_api() -> None:
    uvicorn.run("ontopulse.main:app", host="0.0.0.0", port=8000, reload=False)
