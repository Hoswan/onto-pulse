"""Lightweight per-source circuit breaker and concurrency bulkhead."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from ontopulse.connectors.errors import ConnectorErrorCode, StructuredError


@dataclass
class _SourceCircuit:
    consecutive_failures: int = 0
    open_until: float = 0.0
    last_error_code: str = ""
    last_detail: str = ""


class CircuitBreakerRegistry:
    """Thread-safe per-source circuit breaker + concurrency bulkhead."""

    def __init__(
        self,
        *,
        failure_threshold: int = 5,
        cooldown_seconds: float = 30.0,
        max_concurrent_per_source: int = 16,
    ) -> None:
        self._failure_threshold = failure_threshold
        self._cooldown_seconds = cooldown_seconds
        self._max_concurrent = max_concurrent_per_source
        self._lock = threading.Lock()
        self._circuits: dict[str, _SourceCircuit] = {}
        self._semaphores: dict[str, threading.BoundedSemaphore] = {}

    def check_open(self, source_key: str) -> StructuredError | None:
        now = time.monotonic()
        with self._lock:
            c = self._circuits.get(source_key)
            if c and c.open_until > now:
                remaining = max(1, int(c.open_until - now))
                return StructuredError(
                    error_code=ConnectorErrorCode.CIRCUIT_OPEN,
                    error=f"数据源暂时熔断保护中（剩余约 {remaining} 秒）",
                    detail=f"source={source_key} consecutive_failures={c.consecutive_failures} last={c.last_error_code}: {c.last_detail}",
                    suggestion="该下游连续多次超时或报错，已触发短时熔断避免拖垮会话；请稍后重试或优先排查该下游。",
                    retryable=True,
                )
        return None

    def record_success(self, source_key: str) -> None:
        with self._lock:
            c = self._circuits.get(source_key)
            if c:
                c.consecutive_failures = 0
                c.open_until = 0.0
                c.last_error_code = ""
                c.last_detail = ""

    def record_failure(self, source_key: str, err: StructuredError) -> None:
        # Only trip circuit on upstream availability / timeout / rate-limit faults (not caller bad input)
        if err.error_code not in {
            ConnectorErrorCode.UPSTREAM_TIMEOUT,
            ConnectorErrorCode.UPSTREAM_UNAVAILABLE,
            ConnectorErrorCode.RATE_LIMITED,
        }:
            return
        with self._lock:
            c = self._circuits.setdefault(source_key, _SourceCircuit())
            c.consecutive_failures += 1
            c.last_error_code = str(err.error_code)
            c.last_detail = err.detail[:180]
            if c.consecutive_failures >= self._failure_threshold:
                c.open_until = time.monotonic() + self._cooldown_seconds

    @contextmanager
    def bulkhead(self, source_key: str) -> Iterator[None]:
        with self._lock:
            sem = self._semaphores.setdefault(
                source_key, threading.BoundedSemaphore(self._max_concurrent)
            )
        acquired = sem.acquire(timeout=10.0)
        if not acquired:
            raise TimeoutError(f"数据源并发已满（source={source_key}）")
        try:
            yield
        finally:
            sem.release()

    def reset(self, source_key: str | None = None) -> None:
        with self._lock:
            if source_key is None:
                self._circuits.clear()
            else:
                self._circuits.pop(source_key, None)


_REGISTRY = CircuitBreakerRegistry()


def get_circuit_breaker() -> CircuitBreakerRegistry:
    return _REGISTRY
