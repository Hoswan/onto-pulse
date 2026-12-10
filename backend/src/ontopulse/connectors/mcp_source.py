"""Keep-Data-In-Place External MCP Server Connector for federated tool discovery & read-only invocation."""

from __future__ import annotations

from typing import Any

import httpx

from ontopulse.connectors.base import (
    BaseConnector,
    DiscoveredAsset,
    DiscoveredChunk,
    ProbeResult,
    ScanResult,
)
from ontopulse.models.enums import AssetKind, DataSourceKind

_MUTATING_PREFIXES = ("delete", "drop", "remove", "destroy", "update", "write", "insert", "create", "mutate", "set_")


class McpSourceConnector(BaseConnector):
    """Connects to an external HTTP JSON-RPC 2.0 MCP server to mine tools & federate read-only queries."""

    kind = DataSourceKind.MCP_SERVER

    def _endpoint(self) -> str:
        url = str(self.config.get("endpoint_url") or "").strip()
        if not url:
            raise ValueError("MCP source connector requires `endpoint_url` (HTTP JSON-RPC 2.0 MCP URL)")
        return url

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if token := self.config.get("bearer_token"):
            headers["Authorization"] = f"Bearer {token}"
        if api_key := self.config.get("api_key"):
            hdr_name = str(self.config.get("api_key_header") or "X-API-Key")
            headers[hdr_name] = str(api_key)
        return headers

    def _rpc(self, method: str, params: dict[str, Any] | None = None, req_id: int = 1) -> dict[str, Any]:
        payload = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(self._endpoint(), headers=self._headers(), json=payload)
            resp.raise_for_status()
            data = resp.json()
            if "error" in data and data["error"]:
                raise RuntimeError(f"Upstream MCP error: {data['error']}")
            return data.get("result") or {}

    def test_connection(self) -> tuple[bool, str, dict[str, Any]]:
        try:
            init_res = self._rpc("initialize", {})
            tools_res = self._rpc("tools/list", {}, req_id=2)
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
        init_res = self._rpc("initialize", {})
        tools_res = self._rpc("tools/list", {}, req_id=2)
        tools = tools_res.get("tools") or []
        server_name = str(
            self.config.get("name") or (init_res.get("serverInfo") or {}).get("name") or "external-mcp"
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
                metadata={"endpoint_url": self._endpoint(), "server_info": init_res.get("serverInfo") or {}},
            )
        )

        for idx, tool in enumerate(tools):
            if not isinstance(tool, dict):
                continue
            t_name = str(tool.get("name") or f"tool_{idx}")
            t_desc = str(tool.get("description") or "")
            schema = tool.get("inputSchema") or {}
            is_read_only = not t_name.lower().startswith(_MUTATING_PREFIXES)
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

    def probe(self, action: str, params: dict[str, Any]) -> ProbeResult:
        """Execute a live read-only tool call against the external MCP server."""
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

        arguments = dict(params.get("arguments") or {})
        try:
            res = self._rpc("tools/call", {"name": tool_name, "arguments": arguments}, req_id=3)
            data = res.get("structuredContent") or res.get("content") or res
            return ProbeResult(
                ok=True,
                summary=f"Invoked upstream MCP tool `{tool_name}`",
                data=data,
                source_anchor=f"mcp_call:{self._endpoint()}#{tool_name}",
            )
        except Exception as exc:
            return ProbeResult(ok=False, summary=f"Upstream MCP tool call failed: {exc}")
