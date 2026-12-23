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
    try:
        from ontopulse.core.database import get_session_factory
        from ontopulse.core.llm import refresh_llm_config_from_db

        async with get_session_factory()() as db:
            await refresh_llm_config_from_db(db)
    except Exception:
        pass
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
    @app.get("/readyz", tags=["system"])
    async def health() -> dict[str, str]:
        engine = get_engine()
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return {"status": "ok", "version": __version__}

    @app.get("/metrics", tags=["system"])
    async def prometheus_metrics():
        from fastapi.responses import PlainTextResponse

        from ontopulse.core.database import get_session_factory

        lines = [
            "# HELP ontopulse_up onto-pulse API server health (1 = up)",
            "# TYPE ontopulse_up gauge",
            "ontopulse_up 1",
        ]
        try:
            async with get_session_factory()() as db:
                counts = (
                    await db.execute(
                        text(
                            "SELECT "
                            "(SELECT COUNT(*) FROM namespaces) AS ns_cnt, "
                            "(SELECT COUNT(*) FROM data_sources) AS src_cnt, "
                            "(SELECT COUNT(*) FROM ontology_classes WHERE status = 'published') AS cls_cnt, "
                            "(SELECT COUNT(*) FROM ontology_relations WHERE status = 'published') AS rel_cnt, "
                            "(SELECT COUNT(*) FROM governed_metrics WHERE status = 'published') AS met_cnt, "
                            "(SELECT COUNT(*) FROM eval_scenarios WHERE is_active = true) AS eval_cnt, "
                            "(SELECT COUNT(*) FROM alerts WHERE status = 'open') AS alert_open_cnt, "
                            "(SELECT COUNT(*) FROM background_jobs WHERE status = 'queued') AS jobs_queued_cnt"
                        )
                    )
                ).mappings().one()
                metric_map = {
                    "ontopulse_namespaces_total": counts["ns_cnt"],
                    "ontopulse_data_sources_total": counts["src_cnt"],
                    "ontopulse_published_classes_total": counts["cls_cnt"],
                    "ontopulse_published_relations_total": counts["rel_cnt"],
                    "ontopulse_published_metrics_total": counts["met_cnt"],
                    "ontopulse_active_eval_scenarios_total": counts["eval_cnt"],
                    "ontopulse_open_alerts_total": counts["alert_open_cnt"],
                    "ontopulse_background_jobs_queued": counts["jobs_queued_cnt"],
                }
                for m_name, m_val in metric_map.items():
                    lines.append(f"# TYPE {m_name} gauge")
                    lines.append(f"{m_name} {int(m_val or 0)}")
        except Exception:
            lines.append("ontopulse_db_reachable 0")
        else:
            lines.append("ontopulse_db_reachable 1")
        return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")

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
