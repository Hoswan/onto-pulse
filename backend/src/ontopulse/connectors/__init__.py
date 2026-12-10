"""Zero-copy data source connectors package."""

from ontopulse.connectors.registry import build_connector
from ontopulse.connectors.service import sync_data_source

__all__ = ["build_connector", "sync_data_source"]
