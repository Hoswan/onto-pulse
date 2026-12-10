"""Async worker runner processing PostgreSQL SKIP LOCKED background jobs."""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import socket
import uuid

from ontopulse.connectors.service import sync_data_source
from ontopulse.core.config import get_settings
from ontopulse.core.database import dispose_engine, get_session_factory
from ontopulse.core.logging import configure_logging, get_logger
from ontopulse.models.enums import JobStatus, JobType
from ontopulse.models.orm import BackgroundJob
from ontopulse.worker.queue import claim_next_job

logger = get_logger(__name__)


async def process_one_job(worker_id: str) -> bool:
    """Claim and execute at most one queued job. Returns True if a job was processed."""
    factory = get_session_factory()
    job_id: uuid.UUID | None = None
    job_type: str = ""
    payload: dict = {}

    async with factory() as session:
        job = await claim_next_job(session, worker_id=worker_id)
        if job is None:
            return False
        job_id = job.id
        job_type = job.job_type
        payload = dict(job.payload_json)
        await session.commit()

    logger.info("worker_job_claimed", worker_id=worker_id, job_id=str(job_id), job_type=job_type)

    async with factory() as session:
        job = await session.get(BackgroundJob, job_id)
        if job is None:
            return True
        try:
            if job_type == JobType.SOURCE_SCAN:
                job.progress_stage = "scanning"
                job.progress_pct = 30
                await session.flush()

                source_id = uuid.UUID(str(payload["data_source_id"]))
                summary = await sync_data_source(session, source_id)
                job.result_json = summary.model_dump(mode="json")
                job.status = JobStatus.COMPLETED
                job.progress_stage = "completed"
                job.progress_pct = 100
            elif job_type == JobType.ONTOLOGY_MINE:
                from ontopulse.mining.orchestrator import run_ontology_mining

                job.progress_stage = "mining_ontology"
                job.progress_pct = 35
                await session.flush()

                raw_source_ids = payload.get("source_ids")
                source_ids = [uuid.UUID(str(s)) for s in raw_source_ids] if raw_source_ids else None
                cs = await run_ontology_mining(
                    session,
                    namespace_id=job.namespace_id,
                    ontology_slug=str(payload.get("ontology_slug", "enterprise-domain")),
                    ontology_name=str(payload.get("ontology_name", "Enterprise Domain Ontology")),
                    source_ids=source_ids,
                    prompt=str(payload.get("prompt", "")),
                )
                job.result_json = {"changeset_id": str(cs.id), "summary": cs.summary_json}
                job.status = JobStatus.COMPLETED
                job.progress_stage = "completed"
                job.progress_pct = 100
            else:
                raise NotImplementedError(f"Job type '{job_type}' handler not yet registered")

            await session.commit()
            logger.info("worker_job_completed", job_id=str(job_id), job_type=job_type)
        except Exception as exc:
            await session.rollback()
            async with factory() as err_session:
                err_job = await err_session.get(BackgroundJob, job_id)
                if err_job is not None:
                    err_job.error_message = str(exc)
                    if err_job.attempts < err_job.max_attempts:
                        err_job.status = JobStatus.QUEUED
                        err_job.progress_stage = f"retry_pending_{err_job.attempts}"
                    else:
                        err_job.status = JobStatus.FAILED
                        err_job.progress_stage = "failed"
                    await err_session.commit()
            logger.error("worker_job_failed", job_id=str(job_id), error=str(exc))

    return True


async def worker_loop() -> None:
    """Main polling loop with graceful shutdown on SIGINT/SIGTERM."""
    settings = get_settings()
    worker_id = f"{socket.gethostname()}-{os.getpid()}"
    stop_event = asyncio.Event()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop_event.set)

    logger.info("worker_started", worker_id=worker_id, poll_interval=settings.worker_poll_interval)
    try:
        while not stop_event.is_set():
            did_work = await process_one_job(worker_id)
            if not did_work:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop_event.wait(), timeout=settings.worker_poll_interval)
    finally:
        await dispose_engine()
        logger.info("worker_stopped", worker_id=worker_id)


def run_worker() -> None:
    """CLI entrypoint for `ontopulse-worker`."""
    configure_logging()
    asyncio.run(worker_loop())


if __name__ == "__main__":
    run_worker()
