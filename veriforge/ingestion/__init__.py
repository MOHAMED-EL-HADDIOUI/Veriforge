"""VeriForge ingestion: connectors, parsers, chunkers, pipeline."""

from veriforge.ingestion.connectors import (
    ConnectorError,
    FetchedItem,
    GithubIssuesConnector,
    GithubRepoConnector,
    LocalFileConnector,
    OpenApiConnector,
    UrlConnector,
    make_connector,
)
from veriforge.ingestion.pipeline import IngestionPipeline, IngestReport

__all__ = [
    "ConnectorError",
    "FetchedItem",
    "GithubIssuesConnector",
    "GithubRepoConnector",
    "IngestReport",
    "IngestionPipeline",
    "LocalFileConnector",
    "OpenApiConnector",
    "UrlConnector",
    "make_connector",
]
