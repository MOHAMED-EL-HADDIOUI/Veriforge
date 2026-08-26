"""Connector config schema (S-7) + SSRF guard (S-2, S-6).

Closes the gap the audit flagged: the documented curl walkthrough in
docs/api.md must work against the factory, malformed configs must fail as
clean ConnectorErrors (422 upstream) instead of opaque KeyErrors (500), and
the URL guard must refuse non-public targets without touching the network.
"""

from __future__ import annotations

import pytest

from veriforge.ingestion.connectors import (
    ConnectorError,
    GithubIssuesConnector,
    GithubRepoConnector,
    MultiUrlConnector,
    UrlConnector,
    make_connector,
    validate_fetch_url,
)


# -- documented schemas work --------------------------------------------------------
def test_url_connector_accepts_documented_urls_list():
    conn = make_connector("url", {"urls": ["https://example.com/a", "https://example.com/b"]})
    assert isinstance(conn, MultiUrlConnector)
    assert len(conn.urls) == 2


def test_url_connector_accepts_legacy_url_string():
    conn = make_connector("url", {"url": "https://example.com/a"})
    assert isinstance(conn, MultiUrlConnector) and conn.urls == ["https://example.com/a"]


def test_openapi_connector_accepts_documented_path_and_url_and_location():
    from veriforge.ingestion.connectors import OpenApiConnector as O

    for cfg in ({"path": "x.yaml"}, {"url": "https://example.com/x.yaml"}, {"location": "x.yaml"}):
        assert isinstance(make_connector("openapi", cfg), O)


def test_github_connectors_accept_repo():
    conn = make_connector("github_issue", {"repo": "acme/payments"})
    assert isinstance(conn, GithubIssuesConnector) and conn.kind == "issues"
    conn = make_connector("github_pull_request", {"repo": "acme/payments"})
    assert isinstance(conn, GithubIssuesConnector) and conn.kind == "pulls"


def test_github_connectors_accept_repo_and_token():
    conn = make_connector("github_repository", {"repo": "acme/payments", "token": "t"})
    assert isinstance(conn, GithubRepoConnector) and conn.token == "t"


# -- malformed configs fail fast with actionable errors ------------------------------
@pytest.mark.parametrize("kind,cfg", [
    ("file", {}), ("file", {"p": 1}),
    ("url", {}), ("url", {"urls": []}),
    ("openapi", {}),
    ("github_repository", {}),
])
def test_missing_config_keys_raise_connector_error(kind, cfg):
    with pytest.raises(ConnectorError, match="requires"):
        make_connector(kind, cfg)


def test_unknown_kind_raises_connector_error():
    with pytest.raises(ConnectorError, match="unknown connector kind"):
        make_connector("ftp", {"path": "x"})


# -- SSRF guard ------------------------------------------------------------------------
@pytest.mark.parametrize("url", [
    "http://127.0.0.1/x", "http://169.254.169.254/latest/meta-data",
    "http://10.0.0.1/x", "http://[::1]/x", "file:///etc/passwd",
])
def test_ssrf_guard_refuses_private_and_local_targets(url):
    with pytest.raises(ConnectorError):
        validate_fetch_url(url)


def test_ssrf_guard_blocks_private_fetches_offline():
    """Private targets are rejected before any network I/O."""
    with pytest.raises(ConnectorError):
        UrlConnector("http://127.0.0.1/x").fetch()


def test_multi_url_connector_fails_loudly_when_all_urls_refused():
    conn = MultiUrlConnector(["http://127.0.0.1/x"])
    with pytest.raises(ConnectorError):
        conn.fetch()
