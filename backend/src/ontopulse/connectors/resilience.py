"""Distributed-ready resilience layer: circuit breaker, 3-tier RPM rate limiter, bulkhead & shared token cache.

Supports an optional Redis backend (`ONTOPULSE_REDIS_URL`) for multi-replica deployments and seamlessly
falls back to a thread-safe in-memory backend for single-node / local setups.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from typing import Any

from ontopulse.connectors.errors import ConnectorErrorCode, StructuredError
from ontopulse.core.config import get_settings
from ontopulse.core.i18n import tr


@dataclass
class _SourceCircuit:
    consecutive_failures: int = 0
    open_until: float = 0.0
    last_error_code: str = ""
    last_detail: str = ""


class _InMemoryStore:
    """Thread-safe local resilience state store."""

    name = "memory"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._circuits: dict[str, _SourceCircuit] = {}
        self._rpm_buckets: dict[tuple[str, int], int] = {}
        self._tokens: dict[str, tuple[str, float]] = {}

    def get_circuit(self, key: str) -> _SourceCircuit | None:
        with self._lock:
            c = self._circuits.get(key)
            if not c:
                return None
            return _SourceCircuit(
                consecutive_failures=c.consecutive_failures,
                open_until=c.open_until,
                last_error_code=c.last_error_code,
                last_detail=c.last_detail,
            )

    def set_circuit(self, key: str, circuit: _SourceCircuit, ttl_seconds: int = 300) -> None:
        del ttl_seconds
        with self._lock:
            self._circuits[key] = circuit

    def clear_circuit(self, key: str | None = None) -> None:
        with self._lock:
            if key is None:
                self._circuits.clear()
            else:
                self._circuits.pop(key, None)

    def list_open_circuits(self, now: float) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {
                    "source_key": k,
                    "consecutive_failures": c.consecutive_failures,
                    "remaining_seconds": max(1, int(c.open_until - now)),
                    "last_error_code": c.last_error_code,
                }
                for k, c in self._circuits.items()
                if c.open_until > now
            ]

    def incr_rpm(self, bucket_key: str, window_id: int) -> int:
        with self._lock:
            # Opportunistically prune old minute buckets
            if len(self._rpm_buckets) > 2048:
                self._rpm_buckets = {
                    k: v for k, v in self._rpm_buckets.items() if k[1] >= window_id - 1
                }
            k = (bucket_key, window_id)
            val = self._rpm_buckets.get(k, 0) + 1
            self._rpm_buckets[k] = val
            return val

    def clear_rpm(self) -> None:
        with self._lock:
            self._rpm_buckets.clear()

    def get_token(self, cache_key: str) -> str | None:
        now = time.time()
        with self._lock:
            row = self._tokens.get(cache_key)
            if row and row[1] > now:
                return row[0]
            if row:
                self._tokens.pop(cache_key, None)
            return None

    def set_token(self, cache_key: str, token: str, ttl_seconds: float) -> None:
        if ttl_seconds <= 0:
            return
        with self._lock:
            self._tokens[cache_key] = (token, time.time() + ttl_seconds)

    def clear_tokens(self) -> None:
        with self._lock:
            self._tokens.clear()


class _RedisStore:
    """Optional Redis-backed shared store across multiple API/Worker replicas."""

    name = "redis"

    def __init__(self, redis_url: str, fallback: _InMemoryStore) -> None:
        self._fallback = fallback
        self._prefix = "ontopulse:resilience:"
        self._client: Any = None
        try:
            import redis  # type: ignore[import-not-found]

            self._client = redis.Redis.from_url(
                redis_url,
                socket_connect_timeout=1.5,
                socket_timeout=1.5,
                decode_responses=True,
            )
        except Exception:
            self._client = None

    @property
    def active(self) -> bool:
        return self._client is not None

    def get_circuit(self, key: str) -> _SourceCircuit | None:
        if not self._client:
            return self._fallback.get_circuit(key)
        try:
            raw = self._client.get(f"{self._prefix}cb:{key}")
            if not raw:
                return None
            data = json.loads(raw)
            return _SourceCircuit(
                consecutive_failures=int(data.get("consecutive_failures", 0)),
                open_until=float(data.get("open_until", 0.0)),
                last_error_code=str(data.get("last_error_code", "")),
                last_detail=str(data.get("last_detail", "")),
            )
        except Exception:
            return self._fallback.get_circuit(key)

    def set_circuit(self, key: str, circuit: _SourceCircuit, ttl_seconds: int = 300) -> None:
        self._fallback.set_circuit(key, circuit, ttl_seconds=ttl_seconds)
        if not self._client:
            return
        try:
            payload = json.dumps(
                {
                    "consecutive_failures": circuit.consecutive_failures,
                    "open_until": circuit.open_until,
                    "last_error_code": circuit.last_error_code,
                    "last_detail": circuit.last_detail,
                }
            )
            self._client.setex(f"{self._prefix}cb:{key}", max(30, ttl_seconds), payload)
        except Exception:
            pass

    def clear_circuit(self, key: str | None = None) -> None:
        self._fallback.clear_circuit(key)
        if not self._client:
            return
        try:
            if key is None:
                keys = list(self._client.scan_iter(match=f"{self._prefix}cb:*"))
                if keys:
                    self._client.delete(*keys)
            else:
                self._client.delete(f"{self._prefix}cb:{key}")
        except Exception:
            pass

    def list_open_circuits(self, now: float) -> list[dict[str, Any]]:
        return self._fallback.list_open_circuits(now)

    def incr_rpm(self, bucket_key: str, window_id: int) -> int:
        if not self._client:
            return self._fallback.incr_rpm(bucket_key, window_id)
        try:
            rkey = f"{self._prefix}rpm:{bucket_key}:{window_id}"
            val = int(self._client.incr(rkey))
            if val == 1:
                self._client.expire(rkey, 75)
            return val
        except Exception:
            return self._fallback.incr_rpm(bucket_key, window_id)

    def clear_rpm(self) -> None:
        self._fallback.clear_rpm()

    def get_token(self, cache_key: str) -> str | None:
        if not self._client:
            return self._fallback.get_token(cache_key)
        try:
            val = self._client.get(f"{self._prefix}tok:{cache_key}")
            if val:
                return str(val)
            return self._fallback.get_token(cache_key)
        except Exception:
            return self._fallback.get_token(cache_key)

    def set_token(self, cache_key: str, token: str, ttl_seconds: float) -> None:
        self._fallback.set_token(cache_key, token, ttl_seconds)
        if not self._client or ttl_seconds <= 0:
            return
        with suppress(Exception):
            self._client.setex(f"{self._prefix}tok:{cache_key}", max(5, int(ttl_seconds)), token)

    def clear_tokens(self) -> None:
        self._fallback.clear_tokens()


class CircuitBreakerRegistry:
    """Thread-safe, Redis-capable circuit breaker, 3-tier RPM limiter, bulkhead & OAuth2 token store."""

    def __init__(
        self,
        *,
        failure_threshold: int = 5,
        cooldown_seconds: float = 30.0,
        max_concurrent_per_source: int = 16,
        global_rpm: int | None = None,
        source_rpm: int | None = None,
        actor_rpm: int | None = None,
        redis_url: str | None = None,
    ) -> None:
        self._failure_threshold = failure_threshold
        self._cooldown_seconds = cooldown_seconds
        self._max_concurrent = max_concurrent_per_source
        self._override_global_rpm = global_rpm
        self._override_source_rpm = source_rpm
        self._override_actor_rpm = actor_rpm
        self._lock = threading.Lock()
        self._semaphores: dict[str, threading.BoundedSemaphore] = {}
        self._memory = _InMemoryStore()
        url = (redis_url if redis_url is not None else get_settings().redis_url).strip()
        if url:
            rs = _RedisStore(url, self._memory)
            self._store: _InMemoryStore | _RedisStore = rs if rs.active else self._memory
        else:
            self._store = self._memory

    @property
    def backend_name(self) -> str:
        return self._store.name

    def _effective_rpm_limits(self) -> tuple[int, int, int]:
        s = get_settings()
        return (
            self._override_global_rpm
            if self._override_global_rpm is not None
            else s.rate_limit_global_rpm,
            self._override_source_rpm
            if self._override_source_rpm is not None
            else s.rate_limit_source_rpm,
            self._override_actor_rpm
            if self._override_actor_rpm is not None
            else s.rate_limit_actor_rpm,
        )

    def check_rate_limit(
        self,
        source_key: str,
        actor_key: str | None = None,
    ) -> StructuredError | None:
        """Enforce 3-tier RPM limits (global -> per-source -> per-actor)."""
        global_rpm, source_rpm, actor_rpm = self._effective_rpm_limits()
        now = time.time()
        window_id = int(now // 60)
        retry_after = max(1, 60 - int(now % 60))

        checks: list[tuple[str, str, int]] = []
        if global_rpm > 0:
            checks.append(("global", "global", global_rpm))
        if source_rpm > 0 and source_key:
            checks.append(("source", f"src:{source_key}", source_rpm))
        if actor_rpm > 0 and actor_key:
            checks.append(("actor", f"act:{actor_key}", actor_rpm))

        for tier, bucket, limit in checks:
            count = self._store.incr_rpm(bucket, window_id)
            if count > limit:
                return StructuredError(
                    error_code=ConnectorErrorCode.RATE_LIMITED,
                    error=tr(
                        f"已触发 {tier} 级频率限制（{limit} 次/分钟），请约 {retry_after} 秒后重试",
                        f"{tier.capitalize()} rate limit exceeded ({limit} RPM); retry in ~{retry_after}s",
                    ),
                    detail=f"tier={tier} bucket={bucket} count={count} limit={limit} retry_after={retry_after}s",
                    suggestion=tr(
                        f"请等待约 {retry_after} 秒后再试，或缩小查询范围减少并发请求。",
                        f"Wait ~{retry_after}s before retrying, or narrow your query to reduce request volume.",
                    ),
                    retryable=True,
                    http_status=429,
                )
        return None

    def check_open(self, source_key: str) -> StructuredError | None:
        now = time.time()
        c = self._store.get_circuit(source_key)
        if c and c.open_until > now:
            remaining = max(1, int(c.open_until - now))
            return StructuredError(
                error_code=ConnectorErrorCode.CIRCUIT_OPEN,
                error=tr(
                    f"数据源暂时熔断保护中（剩余约 {remaining} 秒）",
                    f"Data source circuit breaker is open (~{remaining}s remaining)",
                ),
                detail=f"source={source_key} consecutive_failures={c.consecutive_failures} last={c.last_error_code}: {c.last_detail}",
                suggestion=tr(
                    "该下游连续多次超时或报错，已触发短时熔断避免拖垮会话；请稍后重试或优先排查该下游。",
                    "This upstream failed repeatedly and is temporarily circuit-broken; retry shortly or inspect upstream health.",
                ),
                retryable=True,
            )
        return None

    def record_success(self, source_key: str) -> None:
        c = self._store.get_circuit(source_key)
        if c and (c.consecutive_failures > 0 or c.open_until > 0):
            self._store.clear_circuit(source_key)

    def record_failure(self, source_key: str, err: StructuredError) -> None:
        # Only trip circuit on upstream availability / timeout / rate-limit faults (not caller bad input)
        if err.error_code not in {
            ConnectorErrorCode.UPSTREAM_TIMEOUT,
            ConnectorErrorCode.UPSTREAM_UNAVAILABLE,
            ConnectorErrorCode.RATE_LIMITED,
        }:
            return
        c = self._store.get_circuit(source_key) or _SourceCircuit()
        c.consecutive_failures += 1
        c.last_error_code = str(err.error_code)
        c.last_detail = err.detail[:180]
        if c.consecutive_failures >= self._failure_threshold:
            c.open_until = time.time() + self._cooldown_seconds
        self._store.set_circuit(source_key, c, ttl_seconds=int(self._cooldown_seconds) + 120)

    @contextmanager
    def bulkhead(self, source_key: str) -> Iterator[None]:
        with self._lock:
            sem = self._semaphores.setdefault(
                source_key, threading.BoundedSemaphore(self._max_concurrent)
            )
        acquired = sem.acquire(timeout=10.0)
        if not acquired:
            raise TimeoutError(
                tr(
                    f"数据源并发已满（source={source_key}）",
                    f"Data source concurrency bulkhead full (source={source_key})",
                )
            )
        try:
            yield
        finally:
            sem.release()

    def get_cached_token(self, cache_key: str) -> str | None:
        return self._store.get_token(cache_key)

    def set_cached_token(self, cache_key: str, token: str, ttl_seconds: float) -> None:
        self._store.set_token(cache_key, token, ttl_seconds)

    def clear_cached_tokens(self) -> None:
        self._store.clear_tokens()

    def snapshot(self) -> dict[str, Any]:
        global_rpm, source_rpm, actor_rpm = self._effective_rpm_limits()
        return {
            "backend": self.backend_name,
            "rate_limits_rpm": {
                "global": global_rpm,
                "source": source_rpm,
                "actor": actor_rpm,
            },
            "open_circuits": self._store.list_open_circuits(time.time()),
            "max_concurrent_per_source": self._max_concurrent,
        }

    def reset(self, source_key: str | None = None) -> None:
        self._store.clear_circuit(source_key)
        if source_key is None:
            self._store.clear_rpm()


_REGISTRY = CircuitBreakerRegistry()


def get_circuit_breaker() -> CircuitBreakerRegistry:
    return _REGISTRY
