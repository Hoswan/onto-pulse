"""Async worker runner processing PostgreSQL SKIP LOCKED background jobs and zero-config auto-sync schedules."""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import socket
import time
import uuid
from typing import Any

from ontopulse.connectors.service import sync_data_source
from ontopulse.core.config import get_settings
from ontopulse.core.database import dispose_engine, get_session_factory
from ontopulse.core.logging import configure_logging, get_logger
from ontopulse.models.enums import JobStatus, JobType
from ontopulse.models.orm import BackgroundJob, DataSource
from ontopulse.worker.continuations import listen_for_approvals, resume_one
from ontopulse.worker.queue import claim_next_job
from ontopulse.worker.scheduler import enqueue_due_source_scans, maybe_trigger_auto_drift_mining

logger = get_logger(__name__)

SCHEDULER_TICK_SECONDS = 15.0


async def process_one_job(worker_id: str, *, job_id_filter: uuid.UUID | None = None) -> bool:
    """Claim and execute at most one queued job. Returns True if a job was processed."""
    factory = get_session_factory()
    job_id: uuid.UUID | None = None
    job_type: str = ""
    payload: dict[str, Any] = {}

    async with factory() as session:
        job = await claim_next_job(session, worker_id=worker_id, job_id=job_id_filter)
        if job is None:
            await session.commit()
            return False
        job_id = job.id
        job_type = job.job_type
        payload = dict(job.payload_json)
        await session.commit()

    logger.info("worker_job_claimed", worker_id=worker_id, job_id=str(job_id), job_type=job_type)

    async with factory() as session:
        job = await session.get(BackgroundJob, job_id, with_for_update=True)
        if job is None or job.locked_by != worker_id or job.status != JobStatus.RUNNING:
            return True
        try:
            # Refresh persisted LLM settings so worker replicas always reflect Studio UI changes
            from ontopulse.core.llm import refresh_llm_config_from_db

            await refresh_llm_config_from_db(session)
            # Serialize changes in a workspace while unrelated workspaces use separate worker slots.
            from ontopulse.models.orm import Namespace

            await session.get(Namespace, job.namespace_id, with_for_update=True)
            if job_type == JobType.SOURCE_SCAN:
                job.progress_stage = "scanning"
                job.progress_pct = 30
                await session.flush()

                source_id = uuid.UUID(str(payload["data_source_id"]))
                summary = await sync_data_source(session, source_id)
                result_data: dict[str, Any] = summary.model_dump(mode="json")

                # Automatic drift detection -> deduplicated incremental Draft Changeset
                if payload.get("auto_drift", True):
                    source = await session.get(DataSource, source_id)
                    if source is not None:
                        job.progress_stage = "checking_drift"
                        job.progress_pct = 75
                        await session.flush()
                        auto_cs = await maybe_trigger_auto_drift_mining(
                            session,
                            source,
                            summary,
                            trigger=str(payload.get("trigger", "scheduled_auto")),
                        )
                        if auto_cs is not None:
                            result_data["auto_drift_changeset_id"] = str(auto_cs.id)

                job.result_json = result_data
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
                        from .alerts import enqueue

                        await enqueue(
                            err_session, err_job.namespace_id, "后台任务失败", str(job_id)
                        )
                    await err_session.commit()
            logger.error("worker_job_failed", job_id=str(job_id), error=str(exc))

    return True


async def run_scheduler_tick() -> int:
    """Check for due DataSources and enqueue incremental scans. Returns count enqueued."""
    factory = get_session_factory()
    async with factory() as session:
        jobs = await enqueue_due_source_scans(session)
        await session.commit()
        return len(jobs)


async def worker_loop() -> None:
    """Main polling loop with built-in auto-sync scheduler and graceful SIGINT/SIGTERM shutdown."""
    settings = get_settings()
    worker_id = f"{socket.gethostname()}-{os.getpid()}"
    stop_event = asyncio.Event()
    wake = asyncio.Event()
    listener = asyncio.create_task(listen_for_approvals(wake))

    def stop():
        stop_event.set()
        wake.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop)

    logger.info(
        "worker_started",
        worker_id=worker_id,
        poll_interval=settings.worker_poll_interval,
        scheduler_tick_seconds=SCHEDULER_TICK_SECONDS,
    )
    last_schedule_check = 0.0
    last_health_lane = 0.0
    try:
        while not stop_event.is_set():
            wake.clear()
            now_mono = time.monotonic()
            if now_mono - last_schedule_check >= SCHEDULER_TICK_SECONDS:
                try:
                    await run_scheduler_tick()
                    from .alerts import deliver

                    await deliver()
                except Exception as exc:
                    logger.error("auto_sync_scheduler_tick_failed", error=str(exc))
                last_schedule_check = now_mono

            if now_mono - last_health_lane >= 300.0:
                try:
                    from ontopulse.worker.scheduler import run_health_and_retirement_lane

                    async with get_session_factory()() as lane_session:
                        await run_health_and_retirement_lane(lane_session)
                        await lane_session.commit()
                except Exception as exc:
                    logger.error("health_retirement_lane_failed", error=str(exc))
                last_health_lane = now_mono

            completed = await asyncio.gather(
                resume_one(),
                *(
                    process_one_job(f"{worker_id}-{idx}")
                    for idx in range(settings.worker_concurrency)
                ),
                return_exceptions=True,
            )
            for outcome in completed:
                if isinstance(outcome, Exception):
                    logger.error("worker_slot_failed", error=str(outcome))
            if not any(item is True for item in completed):
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(wake.wait(), timeout=settings.worker_poll_interval)
    finally:
        listener.cancel()
        await asyncio.gather(listener, return_exceptions=True)
        await dispose_engine()
        logger.info("worker_stopped", worker_id=worker_id)


def run_worker() -> None:
    """CLI entrypoint for `ontopulse-worker`."""
    configure_logging()
    asyncio.run(worker_loop())


if __name__ == "__main__":
    run_worker()
