"""Keep-Data-In-Place REST / OpenAPI Connector for discovering API contracts & federated GET queries."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urljoin

import httpx
import yaml

from ontopulse.connectors.base import (
    BaseConnector,
    DiscoveredAsset,
    DiscoveredChunk,
    ProbeResult,
    ScanResult,
)
from ontopulse.models.enums import AssetKind, DataSourceKind

from . import transport


class RestApiConnector(BaseConnector):
    """Introspects OpenAPI/Swagger specs (or endpoint descriptors) and executes live read-only GET probes."""

    kind = DataSourceKind.REST_API

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if token := self.config.get("bearer_token"):
            headers["Authorization"] = f"Bearer {token}"
        if api_key := self.config.get("api_key"):
            hdr_name = str(self.config.get("api_key_header") or "X-API-Key")
            headers[hdr_name] = str(api_key)
        extra = self.config.get("headers")
        if isinstance(extra, dict):
            headers.update({str(k): str(v) for k, v in extra.items()})
        return transport.headers(self.config, headers)

    def _load_openapi_spec(self) -> dict[str, Any]:
        # 1. Inline OpenAPI JSON/YAML spec (handy for air-gapped systems or tests)
        if spec := self.config.get("openapi_spec"):
            if isinstance(spec, dict):
                return spec
            if isinstance(spec, str):
                parsed = yaml.safe_load(spec)
                if isinstance(parsed, dict):
                    return parsed

        # 2. Fetch live OpenAPI spec URL
        spec_url = str(self.config.get("openapi_url") or "").strip()
        if not spec_url:
            base = str(self.config.get("base_url") or "").rstrip("/")
            if not base:
                raise ValueError(
                    "REST API connector requires `base_url`, `openapi_url`, or `openapi_spec`"
                )
            spec_url = f"{base}/openapi.json"

        with httpx.Client(timeout=15.0, verify=transport.tls(self.config)) as client:
            resp = client.get(spec_url, headers=self._headers())
            resp.raise_for_status()
            text = resp.text
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                data = yaml.safe_load(text)
            if not isinstance(data, dict):
                raise ValueError("OpenAPI document must parse to a JSON/YAML object")
            return data

    def _declarative_endpoints(self) -> list[dict[str, Any]]:
        eps = self.config.get("endpoints")
        if isinstance(eps, list):
            return [e for e in eps if isinstance(e, dict) and e.get("path")]
        return []

    def _source_key(self) -> str:
        return f"rest:{self.config.get('base_url') or self.config.get('openapi_url') or self.config.get('name') or 'default'}"

    def test_connection(self) -> tuple[bool, str, dict[str, Any]]:
        declarative = self._declarative_endpoints()
        if declarative and not self.config.get("openapi_url") and not self.config.get("openapi_spec"):
            base_url = str(self.config.get("base_url") or "").rstrip("/")
            if not base_url:
                return False, "Declarative REST endpoints require `base_url`", {}
            health_path = str(self.config.get("health_path") or "").strip()
            if health_path:
                try:
                    target = urljoin(base_url + "/", health_path.lstrip("/"))
                    with httpx.Client(timeout=10.0, verify=transport.tls(self.config)) as client:
                        resp = client.get(target, headers=self._headers())
                        resp.raise_for_status()
                except Exception as exc:
                    return False, f"REST health check failed: {exc}", {}
            title = str(self.config.get("name") or base_url)
            return (
                True,
                f"Connected to {title} ({len(declarative)} declarative endpoints)",
                {"title": title, "endpoint_count": len(declarative), "mode": "declarative"},
            )
        try:
            spec = self._load_openapi_spec()
            paths = spec.get("paths") or {}
            schemas = (spec.get("components") or {}).get("schemas") or spec.get("definitions") or {}
            title = (spec.get("info") or {}).get("title") or "REST API"
            return (
                True,
                f"Connected to {title}",
                {"title": title, "endpoint_count": len(paths), "schema_count": len(schemas)},
            )
        except Exception as exc:
            return False, f"REST API connection failed: {exc}", {}

    def scan(self) -> ScanResult:
        declarative = self._declarative_endpoints()
        has_openapi = bool(self.config.get("openapi_spec") or self.config.get("openapi_url"))
        spec: dict[str, Any] = {}
        if has_openapi or not declarative:
            spec = self._load_openapi_spec()
        result = ScanResult()

        info = spec.get("info") or {}
        api_title = str(self.config.get("name") or info.get("title") or "rest-api")
        base_url = str(self.config.get("base_url") or "").rstrip("/")
        if not base_url and spec.get("servers"):
            base_url = str(spec["servers"][0].get("url", "")).rstrip("/")

        root_qname = f"api:{api_title}"
        result.assets.append(
            DiscoveredAsset(
                kind=AssetKind.API_CONTRACT,
                name=api_title,
                qualified_name=root_qname,
                source_anchor=root_qname,
                description=str(info.get("description") or f"HTTP API service at {base_url}"),
                metadata={"base_url": base_url, "version": str(info.get("version") or "")},
            )
        )

        # 1. Extract OpenAPI component schemas as structured domain contracts
        schemas = (spec.get("components") or {}).get("schemas") or spec.get("definitions") or {}
        for schema_name, schema_def in schemas.items():
            if not isinstance(schema_def, dict):
                continue
            props = schema_def.get("properties") or {}
            required = set(schema_def.get("required") or [])
            prop_list = [
                {
                    "name": p_name,
                    "type": str(p_def.get("type") or "string")
                    if isinstance(p_def, dict)
                    else "string",
                    "description": str(p_def.get("description") or "")
                    if isinstance(p_def, dict)
                    else "",
                    "enum": p_def.get("enum") if isinstance(p_def, dict) else None,
                    "required": p_name in required,
                }
                for p_name, p_def in props.items()
            ]
            s_qname = f"{root_qname}:schema:{schema_name}"
            result.assets.append(
                DiscoveredAsset(
                    kind=AssetKind.API_CONTRACT,
                    name=str(schema_name),
                    qualified_name=s_qname,
                    parent_qualified_name=root_qname,
                    source_anchor=f"openapi:{api_title}#/components/schemas/{schema_name}",
                    description=str(
                        schema_def.get("description")
                        or f"API schema `{schema_name}` ({len(prop_list)} fields)"
                    ),
                    metadata={"schema_name": schema_name, "properties": prop_list},
                )
            )

        # 2. Extract OpenAPI GET/POST/PUT/PATCH/DELETE endpoints
        paths = spec.get("paths") or {}
        comp_schemas = (spec.get("components") or {}).get("schemas") or {}
        chunk_idx = 0
        for path_str, methods in paths.items():
            if not isinstance(methods, dict):
                continue
            for method_name, op in methods.items():
                method_up = method_name.upper()
                if method_up not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                    continue
                if not isinstance(op, dict):
                    continue
                op_id = str(
                    op.get("operationId") or f"{method_up}_{path_str.strip('/').replace('/', '_')}"
                )
                summary = str(
                    op.get("summary") or op.get("description") or f"{method_up} {path_str}"
                )
                params = [
                    {
                        "name": pr.get("name"),
                        "in": pr.get("in"),
                        "required": bool(pr.get("required", False)),
                        "description": pr.get("description", ""),
                    }
                    for pr in (op.get("parameters") or [])
                    if isinstance(pr, dict)
                ]
                req_input_schema: dict[str, Any] = {}
                try:
                    rb = (op.get("requestBody") or {}).get("content") or {}
                    rb_json = rb.get("application/json") or {}
                    rb_sch = rb_json.get("schema") or {}
                    if isinstance(rb_sch, dict) and "$ref" in rb_sch:
                        ref_name = str(rb_sch["$ref"]).rsplit("/", 1)[-1]
                        rb_sch = comp_schemas.get(ref_name) or {}
                    if isinstance(rb_sch, dict) and rb_sch:
                        req_input_schema = {
                            "type": "object",
                            "properties": dict(rb_sch.get("properties") or {}),
                            "required": list(rb_sch.get("required") or []),
                        }
                except Exception:
                    req_input_schema = {}

                resp_200 = (op.get("responses") or {}).get("200") or {}
                schema_ref = ""
                try:
                    c_json = (resp_200.get("content") or {}).get("application/json") or {}
                    sch = c_json.get("schema") or {}
                    schema_ref = str(sch.get("$ref") or (sch.get("items") or {}).get("$ref") or "")
                except Exception:
                    schema_ref = ""

                ep_qname = f"{root_qname}:{method_up}:{path_str}"
                anchor = f"openapi:{api_title}:{method_up} {path_str}"
                result.assets.append(
                    DiscoveredAsset(
                        kind=AssetKind.API_ENDPOINT,
                        name=op_id,
                        qualified_name=ep_qname,
                        parent_qualified_name=root_qname,
                        source_anchor=anchor,
                        description=summary,
                        metadata={
                            "base_url": base_url,
                            "method": method_up,
                            "path": path_str,
                            "read_only": method_up == "GET",
                            "parameters": params,
                            "input_schema": req_input_schema,
                            "response_schema_ref": schema_ref,
                            "tags": op.get("tags") or [],
                        },
                    )
                )
                result.chunks.append(
                    DiscoveredChunk(
                        asset_qualified_name=root_qname,
                        chunk_index=chunk_idx,
                        heading_path=f"{api_title} > {method_up} {path_str}",
                        source_anchor=anchor,
                        content=f"{method_up} {path_str} ({op_id}): {summary}\nParams: {params}\nResponseRef: {schema_ref}",
                    )
                )
                chunk_idx += 1

        # 3. Extract declarative non-OpenAPI GET/POST read-only query endpoints
        for ep in declarative:
            method_up = str(ep.get("method") or "GET").upper()
            path_str = str(ep["path"])
            op_id = str(ep.get("name") or f"{method_up}_{path_str.strip('/').replace('/', '_')}")
            summary = str(ep.get("description") or f"{method_up} {path_str}")
            ep_qname = f"{root_qname}:decl:{method_up}:{path_str}:{op_id}"
            anchor = f"http_endpoint:{api_title}:{method_up} {path_str}"
            result.assets.append(
                DiscoveredAsset(
                    kind=AssetKind.API_ENDPOINT,
                    name=op_id,
                    qualified_name=ep_qname,
                    parent_qualified_name=root_qname,
                    source_anchor=anchor,
                    description=summary,
                    metadata={
                        "declarative": True,
                        "base_url": base_url,
                        "method": method_up,
                        "path": path_str,
                        "read_only": bool(ep.get("read_only", True)),
                        "kind": str(ep.get("kind") or ""),
                        "bound_class": ep.get("bound_class") or ep.get("bound_object"),
                        "entity_kind": str(ep.get("entity_kind") or "entity"),
                        "identifier_field": ep.get("identifier_field"),
                        "input_schema": dict(ep.get("input_schema") or {}),
                        "query_contract": dict(ep.get("query_contract") or {}),
                        "param_map": dict(ep.get("param_map") or {}),
                        "body_template": ep.get("body_template"),
                        "items_path": str(ep.get("items_path") or ""),
                        "response_fields": list(ep.get("response_fields") or []),
                        "parameters": list(ep.get("parameters") or []),
                    },
                )
            )
            result.chunks.append(
                DiscoveredChunk(
                    asset_qualified_name=root_qname,
                    chunk_index=chunk_idx,
                    heading_path=f"{api_title} > {method_up} {path_str}",
                    source_anchor=anchor,
                    content=f"{method_up} {path_str} ({op_id}): {summary}\nContract: {ep.get('query_contract') or {}}",
                )
            )
            chunk_idx += 1

        return result

    @staticmethod
    def _extract_items_path(data: Any, items_path: str) -> Any:
        if not items_path:
            return data
        cur = data
        for part in items_path.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                return data
        return cur

    @staticmethod
    def _render_body_template(template: Any, values: dict[str, Any]) -> Any:
        if isinstance(template, str):
            stripped = template.strip()
            if stripped.startswith("{{") and stripped.endswith("}}"):
                key = stripped[2:-2].strip()
                return values.get(key)
            rendered = template
            for k, v in values.items():
                rendered = rendered.replace(f"{{{{{k}}}}}", str(v))
            return rendered
        if isinstance(template, dict):
            out: dict[str, Any] = {}
            for k, v in template.items():
                rv = RestApiConnector._render_body_template(v, values)
                if rv is not None:
                    out[k] = rv
            return out
        if isinstance(template, list):
            return [RestApiConnector._render_body_template(x, values) for x in template]
        return template

    def probe(self, action: str, params: dict[str, Any]) -> ProbeResult:
        """Execute read-only GET (`call_get`), read-only POST search (`call_post_query`), or governed mutation (`call_request`)."""
        from ontopulse.connectors.errors import classify_exception, detect_json_business_error
        from ontopulse.connectors.resilience import get_circuit_breaker

        if action not in ("call_get", "call_post_query", "call_request"):
            return ProbeResult(ok=False, summary=f"Unsupported REST probe action '{action}'")

        base_url = str(self.config.get("base_url") or "").rstrip("/") + "/"
        path = str(params.get("path") or "").lstrip("/")
        if not base_url.strip("/") or not path:
            return ProbeResult(
                ok=False, summary="Both `base_url` (in source config) and `path` are required"
            )

        path_params = params.get("path_params") or {}
        for k, v in path_params.items():
            path = path.replace(f"{{{k}}}", str(v))

        target_url = urljoin(base_url, path)
        if not target_url.startswith(base_url):
            return ProbeResult(ok=False, summary="请求路径不属于已登记的接口范围")
        query_params = params.get("query") or params.get("params") or {}
        method = (
            "GET"
            if action == "call_get"
            else ("POST" if action == "call_post_query" else str(params.get("method") or "POST").upper())
        )
        json_body = params.get("json_body")
        items_path = str(params.get("items_path") or "")
        timeout_s = float(self.config.get("timeout_seconds") or 15.0)
        cb = get_circuit_breaker()
        src_key = self._source_key()

        if action != "call_request":
            from ontopulse.core.auth import actor

            if rl_err := cb.check_rate_limit(src_key, actor.get()):
                return ProbeResult(ok=False, summary=rl_err.error, error_info=rl_err.to_dict())
            if open_err := cb.check_open(src_key):
                return ProbeResult(ok=False, summary=open_err.error, error_info=open_err.to_dict())

        try:
            with cb.bulkhead(src_key), httpx.Client(
                timeout=timeout_s, verify=transport.tls(self.config)
            ) as client:
                if action == "call_get":
                    data = transport.rest_get(
                        client, target_url, dict(query_params), self.config, self._headers()
                    )
                    if biz_err := detect_json_business_error(data, target_url):
                        cb.record_failure(src_key, biz_err)
                        return ProbeResult(
                            ok=False, summary=biz_err.error, error_info=biz_err.to_dict()
                        )
                    cb.record_success(src_key)
                    return ProbeResult(
                        ok=True,
                        data=self._extract_items_path(data, items_path),
                        summary="GET 请求已完成",
                        source_anchor=f"api_get:{target_url}",
                    )
                if action == "call_post_query":
                    body_template = params.get("body_template")
                    payload = (
                        self._render_body_template(body_template, dict(query_params))
                        if body_template is not None
                        else (dict(json_body) if isinstance(json_body, dict) else dict(query_params))
                    )
                    data = transport.rest_post_query(
                        client, target_url, payload, self.config, self._headers()
                    )
                    if biz_err := detect_json_business_error(data, target_url):
                        cb.record_failure(src_key, biz_err)
                        return ProbeResult(
                            ok=False, summary=biz_err.error, error_info=biz_err.to_dict()
                        )
                    cb.record_success(src_key)
                    return ProbeResult(
                        ok=True,
                        data=self._extract_items_path(data, items_path),
                        summary="POST 只读查询已完成",
                        source_anchor=f"api_post_query:{target_url}",
                    )
                headers = self._headers()
                if params.get("idempotency_key"):
                    headers["Idempotency-Key"] = str(params["idempotency_key"])
                resp = client.request(
                    method,
                    target_url,
                    headers=headers,
                    params=query_params or None,
                    json=json_body,
                )
                resp.raise_for_status()
                try:
                    body = resp.json()
                except Exception:
                    body = resp.text[:2000]
                return ProbeResult(
                    ok=True,
                    summary=f"{method} {target_url} returned HTTP {resp.status_code}",
                    data=body,
                    source_anchor=f"api_{method.lower()}:{target_url}",
                )
        except Exception as exc:
            err = classify_exception(exc, source_hint=f"{method} {path}")
            if action != "call_request":
                cb.record_failure(src_key, err)
            return ProbeResult(ok=False, summary=err.error, error_info=err.to_dict())
