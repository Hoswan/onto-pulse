"""Connector factory registry."""

from typing import Any

from ontopulse.connectors.base import BaseConnector
from ontopulse.connectors.codebase import CodebaseConnector
from ontopulse.connectors.documents import DocumentConnector
from ontopulse.connectors.duckdb_connector import DuckDbConnector
from ontopulse.connectors.mcp_source import McpSourceConnector
from ontopulse.connectors.rdbms import RdbmsConnector
from ontopulse.connectors.rest_api import RestApiConnector
from ontopulse.models.enums import DataSourceKind


def build_connector(
    kind: DataSourceKind | str,
    config: dict[str, Any],
    scope_filter: dict[str, Any] | None = None,
) -> BaseConnector:
    """Instantiate the appropriate zero-copy connector for a DataSourceKind."""
    ds_kind = DataSourceKind(kind)
    if ds_kind == DataSourceKind.SAP_ODATA:
        connector = RestApiConnector(
            config={**config, "pagination": {"items": "value", "param": "__odata_link"}},
            scope_filter=scope_filter,
        )
        connector.kind = ds_kind
        return connector
    if ds_kind in (
        DataSourceKind.HIVE,
        DataSourceKind.CLICKHOUSE,
        DataSourceKind.STARROCKS,
        DataSourceKind.SNOWFLAKE,
        DataSourceKind.POSTGRES,
        DataSourceKind.MYSQL,
        DataSourceKind.SQLITE,
    ):
        return RdbmsConnector(kind=ds_kind, config=config, scope_filter=scope_filter)
    if ds_kind == DataSourceKind.DUCKDB:
        return DuckDbConnector(config=config, scope_filter=scope_filter)
    if ds_kind == DataSourceKind.DOCUMENTS:
        return DocumentConnector(config=config, scope_filter=scope_filter)
    if ds_kind == DataSourceKind.CODEBASE:
        return CodebaseConnector(config=config, scope_filter=scope_filter)
    if ds_kind == DataSourceKind.REST_API:
        return RestApiConnector(config=config, scope_filter=scope_filter)
    if ds_kind == DataSourceKind.MCP_SERVER:
        return McpSourceConnector(config=config, scope_filter=scope_filter)
    raise ValueError(f"No connector registered for kind: {kind}")
