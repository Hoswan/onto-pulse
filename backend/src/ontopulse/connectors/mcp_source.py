"""Keep-Data-In-Place External MCP Server Connector with persistent HTTP session pooling."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import threading
import time
from dataclasses import dataclass, field
from typing import Any

import httpx
import httpx2
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client

from ontopulse.connectors.base import (
    BaseConnector,
    DiscoveredAsset,
    DiscoveredChunk,
    ProbeResult,
    ScanResult,
)
from ontopulse.models.enums import AssetKind, DataSourceKind

from . import transport

_MUTATING_PREFIXES = (
    "delete",
    "drop",
    "remove",
    "destroy",
    "update",
    "write",
    "insert",
    "create",
    "mutate",
    "set_",
)

_SESSION_TTL_SECONDS = 300.0


@dataclass
class _PooledMcpSession:
    client: httpx.Client
    expires_at: float
    session_id: str | None = None
    init_result: dict[str, Any] = field(default_factory=dict)
    initialized: bool = False
    legacy: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock)


_SESSION_POOL_LOCK = threading.Lock()
_MCP_SESSION_POOL: dict[str, _PooledMcpSession] = {}


def clear_mcp_session_pool() -> None:
    """Close and evict all cached MCP HTTP sessions (used in tests and config refreshes)."""
    with _SESSION_POOL_LOCK:
        for entry in _MCP_SESSION_POOL.values():
            with contextlib.suppress(Exception):
                entry.client.close()
        _MCP_SESSION_POOL.clear()
    cache = getattr(McpSourceConnector, "_tool_cache", None)
    if isinstance(cache, dict):
        cache.clear()


class McpSourceConnector(BaseConnector):
    """Connects to an external HTTP JSON-RPC 2.0 MCP server to mine tools & federate read-only queries."""

    kind = DataSourceKind.MCP_SERVER
    legacy: bool = False

    def _endpoint(self) -> str:
        url = str(self.config.get("endpoint_url") or "").strip()
        if not url:
            raise ValueError(
                "MCP source connector requires `endpoint_url` (HTTP JSON-RPC 2.0 MCP URL)"
            )
        return url

    def _session_key(self) -> str:
        auth_sig = hashlib.sha256(
            f"{self.config.get('bearer_token', '')}:{self.config.get('api_key', '')}".encode()
        ).hexdigest()[:16]
        return f"{self._endpoint()}|{auth_sig}"

    def _get_session(self) -> _PooledMcpSession:
        key = self._session_key()
        now = time.monotonic()
        with _SESSION_POOL_LOCK:
            existing = _MCP_SESSION_POOL.get(key)
            if existing is not None and existing.expires_at > now and not existing.client.is_closed:
                return existing
            if existing is not None:
                with contextlib.suppress(Exception):
                    existing.client.close()
            entry = _PooledMcpSession(
                client=httpx.Client(timeout=20.0, verify=transport.tls(self.config)),
                expires_at=now + _SESSION_TTL_SECONDS,
            )
            _MCP_SESSION_POOL[key] = entry
            return entry

    def _evict_session(self) -> None:
        key = self._session_key()
        with _SESSION_POOL_LOCK:
            existing = _MCP_SESSION_POOL.pop(key, None)
            if existing is not None:
                with contextlib.suppress(Exception):
                    existing.client.close()

    def _headers(self, session_id: str | None = None) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if session_id:
            headers["Mcp-Session-Id"] = session_id
        if token := self.config.get("bearer_token"):
            headers["Authorization"] = f"Bearer {token}"
        if api_key := self.config.get("api_key"):
            hdr_name = str(self.config.get("api_key_header") or "X-API-Key")
            headers[hdr_name] = str(api_key)
        return transport.headers(self.config, headers)

    def _rpc(
        self, method: str, params: dict[str, Any] | None = None, req_id: int = 1
    ) -> dict[str, Any]:
        payload = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
        sess = self._get_session()
        with sess.lock:
            resp = sess.client.post(
                self._endpoint(), headers=self._headers(sess.session_id), json=payload
            )
            if resp.status_code in (400, 404) and sess.session_id and method != "initialize":
                # Session expired upstream -> evict & re-initialize once
                sess.session_id = None
                sess.initialized = False
                init_resp = sess.client.post(
                    self._endpoint(),
                    headers=self._headers(),
                    json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                )
                init_resp.raise_for_status()
                if sid := init_resp.headers.get("mcp-session-id"):
                    sess.session_id = sid
                sess.initialized = True
                resp = sess.client.post(
                    self._endpoint(), headers=self._headers(sess.session_id), json=payload
                )
            resp.raise_for_status()
            if sid := resp.headers.get("mcp-session-id"):
                sess.session_id = sid
            sess.expires_at = time.monotonic() + _SESSION_TTL_SECONDS
            data = resp.json()
            if "error" in data and data["error"]:
                raise RuntimeError(f"Upstream MCP error: {data['error']}")
            return data.get("result") or {}

    def _ensure_rpc_initialized(self) -> dict[str, Any]:
        sess = self._get_session()
        if sess.initialized and sess.init_result is not None:
            return sess.init_result
        init_res = self._rpc("initialize", {})
        sess.init_result = init_res
        sess.initialized = True
        return init_res

    async def _sdk(
        self, tool_name: str = "", arguments: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        headers = {k: v for k, v in self._headers().items() if k not in {"Content-Type", "Accept"}}
        async with (
            asyncio.timeout(25),
            httpx2.AsyncClient(
                timeout=25, headers=headers, verify=transport.tls(self.config)
            ) as http_client,
            streamable_http_client(self._endpoint(), http_client=http_client) as pipes,
            ClientSession(*pipes[:2]) as client,
        ):
            init = await client.initialize()
            info = init.model_dump(by_alias=True)
            if tool_name:
                result = await client.call_tool(tool_name, arguments or {})
                return info, result.model_dump(by_alias=True, exclude_none=True)
            tools = []
            cursor = None
            for _ in range(100):
                page = await client.list_tools(
                    params=types.PaginatedRequestParams(cursor=cursor) if cursor else None
                )
                tools.extend(t.model_dump(by_alias=True, exclude_none=True) for t in page.tools)
                cursor = page.next_cursor
                if not cursor:
                    return info, {"tools": tools}
            raise ValueError("工具列表分页超限")

    def _request(
        self, tool_name: str = "", arguments: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        mode = self.config.get("transport", "auto")
        sess = self._get_session()
        if mode == "legacy" or sess.legacy:
            init = self._ensure_rpc_initialized()
            self.legacy = True
            if tool_name:
                return init, self._rpc(
                    "tools/call", {"name": tool_name, "arguments": arguments or {}}, req_id=3
                )
            return init, self._rpc("tools/list", {}, req_id=2)

        try:
            return asyncio.run(self._sdk(tool_name, arguments))
        except Exception as exc:
            # Only retry discovery against a legacy JSON-RPC endpoint. Never retry a tool call.
            if mode != "auto" or tool_name:
                while isinstance(exc, BaseExceptionGroup):
                    exc = exc.exceptions[0]
                raise ValueError(str(exc)) from exc
        init = self._ensure_rpc_initialized()
        self.legacy = True
        sess.legacy = True
        return init, self._rpc("tools/list", {}, req_id=2)

    def test_connection(self) -> tuple[bool, str, dict[str, Any]]:
        try:
            init_res, tools_res = self._request()
            tools = tools_res.get("tools") or []
            server_info = init_res.get("serverInfo") or {}
            return (
                True,
                f"Connected to MCP server '{server_info.get('name', 'remote')}' ({len(tools)} tools)",
                {"server_info": server_info, "tool_count": len(tools)},
            )
        except Exception as exc:
            return False, f"External MCP connection failed: {exc}", {}

    def scan(self) -> ScanResult:
        init_res, tools_res = self._request()
        tools = tools_res.get("tools") or []
        server_name = str(
            self.config.get("name")
            or (init_res.get("serverInfo") or {}).get("name")
            or "external-mcp"
        )

        result = ScanResult()
        root_qname = f"mcp:{server_name}"
        result.assets.append(
            DiscoveredAsset(
                kind=AssetKind.API_CONTRACT,
                name=server_name,
                qualified_name=root_qname,
                source_anchor=f"{root_qname}@{self._endpoint()}",
                description=f"External MCP Server ({len(tools)} discovered tools)",
                metadata={
                    "endpoint_url": self._endpoint(),
                    "server_info": init_res.get("serverInfo") or {},
                },
            )
        )

        for idx, tool in enumerate(tools):
            if not isinstance(tool, dict):
                continue
            t_name = str(tool.get("name") or f"tool_{idx}")
            t_desc = str(tool.get("description") or "")
            schema = tool.get("inputSchema") or {}
            is_read_only = self._readable(t_name, tool)
            anchor = f"mcp:{server_name}:tool/{t_name}"

            result.assets.append(
                DiscoveredAsset(
                    kind=AssetKind.MCP_TOOL,
                    name=t_name,
                    qualified_name=f"{root_qname}:{t_name}",
                    parent_qualified_name=root_qname,
                    source_anchor=anchor,
                    description=t_desc,
                    metadata={
                        "endpoint_url": self._endpoint(),
                        "tool_name": t_name,
                        "input_schema": schema,
                        "read_only": is_read_only,
                    },
                )
            )
            result.chunks.append(
                DiscoveredChunk(
                    asset_qualified_name=root_qname,
                    chunk_index=idx,
                    heading_path=f"{server_name} > MCP tool {t_name}",
                    source_anchor=anchor,
                    content=f"MCP Tool `{t_name}`: {t_desc}\nInputSchema: {schema}",
                )
            )

        return result

    def _readable(self, name: str, tool: dict[str, Any]) -> bool:
        hint = (tool.get("annotations") or {}).get("readOnlyHint")
        return (
            hint is not False
            and not name.lower().startswith(_MUTATING_PREFIXES)
            and (
                hint is True
                or name in self.scope_filter.get("read_tools", [])
                or name.lower().startswith(
                    (
                        "get",
                        "list",
                        "lookup",
                        "find",
                        "read",
                        "search",
                        "query",
                        "fetch",
                        "count",
                        "describe",
                    )
                )
            )
        )

    def execute_approved(self, tool_name: str, parameters: dict[str, Any]) -> ProbeResult:
        """Only the approval handler calls this method. No fallback on a tool invocation."""
        try:
            _, listed = self._request()
            if not any(t["name"] == tool_name for t in listed["tools"]):
                raise ValueError()
            if self.legacy:
                result = self._rpc(
                    "tools/call", {"name": tool_name, "arguments": parameters}, req_id=3
                )
            else:
                _, result = self._request(tool_name, parameters)
            if result.get("isError"):
                return ProbeResult(ok=False, summary="上游动作返回错误")
            return ProbeResult(
                ok=True,
                summary="已调用获批动作",
                data=result.get("structuredContent", result.get("content")),
            )
        except Exception:
            return ProbeResult(ok=False, summary="未能确认上游结果，请在目标系统核实")

    def probe(self, action: str, params: dict[str, Any]) -> ProbeResult:
        """Execute a live read-only tool call against the external MCP server."""
        from ontopulse.connectors.errors import classify_exception, detect_json_business_error
        from ontopulse.connectors.resilience import get_circuit_breaker

        if action != "call_tool":
            return ProbeResult(ok=False, summary=f"Unsupported MCP probe action: '{action}'")

        tool_name = str(params.get("tool_name") or "").strip()
        if not tool_name:
            return ProbeResult(ok=False, summary="Missing `tool_name` parameter")
        if tool_name.lower().startswith(_MUTATING_PREFIXES):
            return ProbeResult(
                ok=False,
                summary=f"Safety guard blocked potentially mutating upstream MCP tool '{tool_name}'",
            )

        endpoint = self._endpoint()
        src_key = f"mcp:{endpoint}"
        from ontopulse.core.auth import actor

        cb = get_circuit_breaker()
        if rl_err := cb.check_rate_limit(src_key, actor.get()):
            return ProbeResult(ok=False, summary=rl_err.error, error_info=rl_err.to_dict())
        if open_err := cb.check_open(src_key):
            return ProbeResult(ok=False, summary=open_err.error, error_info=open_err.to_dict())

        arguments = dict(params.get("arguments") or {})
        try:
            with cb.bulkhead(src_key):
                cache = getattr(McpSourceConnector, "_tool_cache", None)
                if cache is None:
                    cache = {}
                    McpSourceConnector._tool_cache = cache  # type: ignore[attr-defined]
                now = time.monotonic()
                cached = cache.get(endpoint)
                if cached and cached[2] > now:
                    listed, self.legacy = cached[0], cached[1]
                else:
                    _, listed = self._request()
                    cache[endpoint] = (listed, self.legacy, now + 120.0)

                tool = next((x for x in listed["tools"] if x["name"] == tool_name), None)
                if not tool or not self._readable(tool_name, tool):
                    return ProbeResult(ok=False, summary="该工具未确认为只读")

                def fetch(args: dict[str, Any]) -> Any:
                    if self.legacy:
                        self._ensure_rpc_initialized()
                        res = self._rpc(
                            "tools/call", {"name": tool_name, "arguments": args}, req_id=3
                        )
                    else:
                        _, res = self._request(tool_name, args)
                    if res.get("isError"):
                        raise ValueError(str(res.get("content") or "上游工具执行失败"))
                    return (
                        res.get("structuredContent")
                        if "structuredContent" in res
                        else res.get("content") or res
                    )

                data = transport.drain(fetch, arguments, self.config)
                if biz_err := detect_json_business_error(data, f"{endpoint}#{tool_name}"):
                    cb.record_failure(src_key, biz_err)
                    return ProbeResult(
                        ok=False, summary=biz_err.error, error_info=biz_err.to_dict()
                    )
                cb.record_success(src_key)
                return ProbeResult(
                    ok=True,
                    summary=f"Invoked upstream MCP tool `{tool_name}`",
                    data=data,
                    source_anchor=f"mcp_call:{endpoint}#{tool_name}",
                )
        except Exception as exc:
            err = classify_exception(exc, source_hint=f"mcp:{tool_name}")
            cb.record_failure(src_key, err)
            return ProbeResult(ok=False, summary=err.error, error_info=err.to_dict())
