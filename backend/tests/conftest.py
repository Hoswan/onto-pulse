"""Pytest session hooks ensuring test-created namespaces never pollute local/dev databases."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import delete, select

from ontopulse.core.database import dispose_engine, get_session_factory
from ontopulse.models.orm import Namespace


async def _snapshot_namespace_ids() -> set[uuid.UUID] | None:
    try:
        factory = get_session_factory()
        async with factory() as session:
            ids = set((await session.scalars(select(Namespace.id))).all())
        await dispose_engine()
        return ids
    except Exception:
        await dispose_engine()
        return None


async def _cleanup_new_namespaces(preexisting: set[uuid.UUID]) -> None:
    try:
        factory = get_session_factory()
        async with factory() as session:
            current_ids = set((await session.scalars(select(Namespace.id))).all())
            to_delete = current_ids - preexisting
            if to_delete:
                await session.execute(delete(Namespace).where(Namespace.id.in_(to_delete)))
                await session.commit()
    except Exception:
        pass
    finally:
        await dispose_engine()


@pytest.fixture(scope="session", autouse=True)
def _cleanup_test_namespaces() -> Iterator[None]:
    """Snapshot existing namespaces before pytest starts and remove test-created ones on exit."""
    preexisting = asyncio.run(_snapshot_namespace_ids())
    yield
    if preexisting is not None:
        asyncio.run(_cleanup_new_namespaces(preexisting))
