"""Structured, agent-readable error classification for connectors and retrieval."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import httpx

from ontopulse.core.i18n import tr


class ConnectorErrorCode(StrEnum):
    UPSTREAM_TIMEOUT = "UPSTREAM_TIMEOUT"
    UPSTREAM_UNAVAILABLE = "UPSTREAM_UNAVAILABLE"
    RATE_LIMITED = "RATE_LIMITED"
    AUTH_FAILED = "AUTH_FAILED"
    AUTH_EXPIRED = "AUTH_EXPIRED"
    MISSING_REQUIRED_INPUT = "MISSING_REQUIRED_INPUT"
    INVALID_FILTER_OPERATOR = "INVALID_FILTER_OPERATOR"
    RESOURCE_NOT_FOUND = "RESOURCE_NOT_FOUND"
    RESOURCE_RETIRED = "RESOURCE_RETIRED"
    UPSTREAM_BAD_RESPONSE = "UPSTREAM_BAD_RESPONSE"
    CIRCUIT_OPEN = "CIRCUIT_OPEN"
    INTERNAL_ERROR = "INTERNAL_ERROR"


@dataclass(slots=True)
class StructuredError:
    error_code: ConnectorErrorCode
    error: str
    detail: str
    suggestion: str
    retryable: bool = False
    http_status: int | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "ok": False,
            "incomplete": True,
            "error_code": str(self.error_code),
            "error": self.error,
            "detail": self.detail,
            "suggestion": self.suggestion,
            "retryable": self.retryable,
        }
        if self.http_status is not None:
            out["http_status"] = self.http_status
        return out


def classify_http_response(
    status_code: int, body_text: str = "", url: str = ""
) -> StructuredError:
    snippet = (body_text or "").strip()[:300]
    loc = f" ({url})" if url else ""
    if status_code == 400 or status_code == 422:
        return StructuredError(
            error_code=ConnectorErrorCode.MISSING_REQUIRED_INPUT
            if any(k in snippet.lower() for k in ("required", "missing", "param", "必填", "缺少"))
            else ConnectorErrorCode.UPSTREAM_BAD_RESPONSE,
            error=tr(
                f"上游拒绝查询参数（HTTP {status_code}）",
                f"Upstream rejected query parameters (HTTP {status_code})",
            ),
            detail=f"HTTP {status_code}{loc}: {snippet or 'Bad request'}",
            suggestion=tr(
                "请检查 schema show 声明的必填输入组与过滤字段格式后重试。",
                "Check the required input groups and filter formats in `schema show` or `schema operator` and retry.",
            ),
            retryable=False,
            http_status=status_code,
        )
    if status_code == 401:
        expired = any(k in snippet.lower() for k in ("expired", "token", "过期"))
        return StructuredError(
            error_code=ConnectorErrorCode.AUTH_EXPIRED if expired else ConnectorErrorCode.AUTH_FAILED,
            error=tr(
                "上游服务鉴权失败或令牌已过期（HTTP 401）",
                "Upstream authentication failed or token expired (HTTP 401)",
            ),
            detail=f"HTTP 401{loc}: {snippet or 'Unauthorized'}",
            suggestion=tr(
                "请刷新数据源凭证（OAuth2 / Bearer Token / API Key）后重试。",
                "Refresh the data source credentials (OAuth2 / Bearer Token / API Key) and retry.",
            ),
            retryable=False,
            http_status=401,
        )
    if status_code == 403:
        return StructuredError(
            error_code=ConnectorErrorCode.AUTH_FAILED,
            error=tr(
                "当前数据源凭证无权访问目标接口（HTTP 403）",
                "Data source credential lacks permission for target endpoint (HTTP 403)",
            ),
            detail=f"HTTP 403{loc}: {snippet or 'Forbidden'}",
            suggestion=tr(
                "请检查数据源服务账号权限或目标资源白名单配置。",
                "Verify service account permissions or upstream allowlist configuration.",
            ),
            retryable=False,
            http_status=403,
        )
    if status_code == 404:
        return StructuredError(
            error_code=ConnectorErrorCode.RESOURCE_NOT_FOUND,
            error=tr(
                "上游接口路径或目标资源不存在（HTTP 404）",
                "Upstream endpoint or target resource not found (HTTP 404)",
            ),
            detail=f"HTTP 404{loc}: {snippet or 'Not Found'}",
            suggestion=tr(
                "请核对接口路径模板参数或重新扫描数据源以同步最新契约。",
                "Verify path template parameters or re-scan the data source to sync the latest contract.",
            ),
            retryable=False,
            http_status=404,
        )
    if status_code == 429:
        return StructuredError(
            error_code=ConnectorErrorCode.RATE_LIMITED,
            error=tr("上游服务触发限流（HTTP 429）", "Upstream rate limit exceeded (HTTP 429)"),
            detail=f"HTTP 429{loc}: {snippet or 'Too Many Requests'}",
            suggestion=tr("请缩小查询范围或稍后重试。", "Narrow the query scope or retry after a short backoff."),
            retryable=True,
            http_status=429,
        )
    if status_code == 504:
        return StructuredError(
            error_code=ConnectorErrorCode.UPSTREAM_TIMEOUT,
            error=tr("上游网关响应超时（HTTP 504）", "Upstream gateway timeout (HTTP 504)"),
            detail=f"HTTP 504{loc}: {snippet or 'Gateway Timeout'}",
            suggestion=tr(
                "目标服务处理缓慢或存在慢查询/缺索引风险；可缩小时间窗口或检查目标库执行计划。",
                "The target service is slow or hit a slow query / missing index; narrow the time window or inspect query plans.",
            ),
            retryable=True,
            http_status=504,
        )
    if status_code >= 500:
        return StructuredError(
            error_code=ConnectorErrorCode.UPSTREAM_UNAVAILABLE,
            error=tr(
                f"上游服务异常不可用（HTTP {status_code}）",
                f"Upstream service unavailable (HTTP {status_code})",
            ),
            detail=f"HTTP {status_code}{loc}: {snippet or 'Server Error'}",
            suggestion=tr(
                "上游依赖处于异常状态，当前结论已标记 incomplete=true；请先排查上游服务健康度。",
                "Upstream dependency is unhealthy; result marked incomplete=true. Check upstream health first.",
            ),
            retryable=True,
            http_status=status_code,
        )
    return StructuredError(
        error_code=ConnectorErrorCode.UPSTREAM_BAD_RESPONSE,
        error=tr(
            f"上游返回非预期状态（HTTP {status_code}）",
            f"Unexpected upstream status (HTTP {status_code})",
        ),
        detail=f"HTTP {status_code}{loc}: {snippet}",
        suggestion=tr("请检查目标接口契约与响应格式。", "Check target endpoint contract and response format."),
        retryable=False,
        http_status=status_code,
    )


def detect_json_business_error(data: Any, url: str = "") -> StructuredError | None:
    """Detect HTTP-200 JSON payloads carrying upstream business failure codes."""
    if not isinstance(data, dict):
        return None
    if data.get("success") is False or data.get("ok") is False:
        raw_code = str(data.get("error_code") or data.get("code") or "").upper()
        msg = str(data.get("message") or data.get("error") or data.get("detail") or "Upstream error")
        if "TIMEOUT" in raw_code or "timeout" in msg.lower():
            return StructuredError(
                error_code=ConnectorErrorCode.UPSTREAM_TIMEOUT,
                error=tr(f"上游业务执行超时：{msg}", f"Upstream execution timeout: {msg}"),
                detail=f"{raw_code or 'TIMEOUT'} ({url}): {msg[:240]}",
                suggestion=tr(
                    "上游执行超时（常见于慢查询或下游阻塞），请缩小查询窗口或检查慢查询日志与索引。",
                    "Upstream execution timed out (often a slow query or missing index); narrow the window or inspect slow logs and indexes.",
                ),
                retryable=True,
            )
        if "RATE" in raw_code or "LIMIT" in raw_code or "THROTTL" in raw_code:
            return StructuredError(
                error_code=ConnectorErrorCode.RATE_LIMITED,
                error=tr(f"上游限流：{msg}", f"Upstream rate limited: {msg}"),
                detail=f"{raw_code} ({url}): {msg[:240]}",
                suggestion=tr(
                    "请降低查询频率或缩小单次请求窗口。",
                    "Reduce query rate or narrow the request window.",
                ),
                retryable=True,
            )
        if "AUTH" in raw_code or "TOKEN" in raw_code or "PERMISSION" in raw_code:
            return StructuredError(
                error_code=ConnectorErrorCode.AUTH_FAILED,
                error=tr(f"上游鉴权拒绝：{msg}", f"Upstream auth rejected: {msg}"),
                detail=f"{raw_code} ({url}): {msg[:240]}",
                suggestion=tr(
                    "请核对数据源访问凭证与接口权限。",
                    "Check data source credentials and endpoint permissions.",
                ),
                retryable=False,
            )
        return StructuredError(
            error_code=ConnectorErrorCode.UPSTREAM_BAD_RESPONSE,
            error=tr(f"上游返回业务错误：{msg}", f"Upstream business error: {msg}"),
            detail=f"{raw_code or 'ERR'} ({url}): {msg[:240]}",
            suggestion=tr(
                "请核对查询参数与上游服务日志。",
                "Check query parameters and upstream service logs.",
            ),
            retryable=False,
        )
    return None


def classify_exception(exc: Exception, source_hint: str = "") -> StructuredError:
    """Classify Python/HTTPX/SQL/MCP exceptions into structured, agent-actionable errors."""
    msg = str(exc).strip()
    low = msg.lower()
    loc = f" [{source_hint}]" if source_hint else ""

    if isinstance(exc, httpx.HTTPStatusError):
        return classify_http_response(
            exc.response.status_code, exc.response.text, str(exc.request.url)
        )
    if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        return StructuredError(
            error_code=ConnectorErrorCode.UPSTREAM_TIMEOUT,
            error=tr(f"下游请求超时{loc}", f"Upstream request timed out{loc}"),
            detail=f"{type(exc).__name__}: {msg or 'Request timed out'}",
            suggestion=tr(
                "目标服务或数据库响应超时，请检查是否存在慢查询/缺失索引，或缩小查询时间窗口。",
                "Target service or database timed out; check for slow queries/missing indexes or narrow the query window.",
            ),
            retryable=True,
        )
    if isinstance(exc, (httpx.ConnectError, httpx.NetworkError, ConnectionError)):
        return StructuredError(
            error_code=ConnectorErrorCode.UPSTREAM_UNAVAILABLE,
            error=tr(f"无法连接到下游服务{loc}", f"Cannot connect to upstream service{loc}"),
            detail=f"{type(exc).__name__}: {msg}",
            suggestion=tr(
                "请检查目标服务是否在线、网络连通性与地址配置。",
                "Verify the target service is online and check network connectivity and URL configuration.",
            ),
            retryable=True,
        )
    if any(k in low for k in ("timeout", "timed out", "statement timeout", "canceling statement")):
        return StructuredError(
            error_code=ConnectorErrorCode.UPSTREAM_TIMEOUT,
            error=tr(f"下游查询执行超时{loc}", f"Upstream query execution timed out{loc}"),
            detail=msg[:300],
            suggestion=tr(
                "查询执行超时，可能存在全表扫描或未命中索引，请缩小过滤条件或核查表索引。",
                "Query execution timed out (possible full table scan or missing index); narrow filters or inspect table indexes.",
            ),
            retryable=True,
        )
    if any(k in low for k in ("429", "rate limit", "too many requests", "限流")):
        return StructuredError(
            error_code=ConnectorErrorCode.RATE_LIMITED,
            error=tr(f"下游触发限流{loc}", f"Upstream rate limit triggered{loc}"),
            detail=msg[:300],
            suggestion=tr(
                "请稍后重试或减少并发查询。",
                "Retry later or reduce concurrent requests.",
            ),
            retryable=True,
        )
    if any(k in low for k in ("401", "403", "unauthorized", "forbidden", "authentication failed")):
        return StructuredError(
            error_code=ConnectorErrorCode.AUTH_FAILED,
            error=tr(f"下游鉴权失败{loc}", f"Upstream authentication failed{loc}"),
            detail=msg[:300],
            suggestion=tr(
                "请检查数据源凭证配置与访问权限。",
                "Check data source credentials and access permissions.",
            ),
            retryable=False,
        )
    if any(k in low for k in ("does not exist", "no such table", "404", "not found")):
        return StructuredError(
            error_code=ConnectorErrorCode.RESOURCE_NOT_FOUND,
            error=tr(f"下游资源不存在{loc}", f"Upstream resource not found{loc}"),
            detail=msg[:300],
            suggestion=tr(
                "底层表、列或接口可能已发生漂移，请重新扫描数据源并核对映射。",
                "Underlying table, column, or endpoint may have drifted; re-scan the data source and verify mappings.",
            ),
            retryable=False,
        )
    return StructuredError(
        error_code=ConnectorErrorCode.UPSTREAM_UNAVAILABLE,
        error=tr(f"下游调用失败{loc}", f"Upstream call failed{loc}"),
        detail=msg[:300] or type(exc).__name__,
        suggestion=tr(
            "请检查下游服务状态与查询参数。",
            "Check upstream service status and query parameters.",
        ),
        retryable=True,
    )
