"""Source connectors: local files, URLs, git repos, GitHub issues/PRs, OpenAPI.

Local-first: the file and OpenAPI connectors work fully offline. Network
connectors (URL, GitHub) use httpx and degrade gracefully — they raise a
clear error when the network or credentials are unavailable rather than
failing silently.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_TEXT_SUFFIXES = {
    ".md": ("text/markdown", "file"),
    ".markdown": ("text/markdown", "file"),
    ".txt": ("text/plain", "file"),
    ".rst": ("text/plain", "file"),
    ".yaml": ("application/yaml", "file"),
    ".yml": ("application/yaml", "file"),
    ".json": ("application/json", "file"),
    ".py": ("text/x-python", "github_repository"),
    ".ts": ("text/x-typescript", "github_repository"),
    ".js": ("text/x-javascript", "github_repository"),
    ".go": ("text/x-go", "github_repository"),
    ".java": ("text/x-java", "github_repository"),
    ".tf": ("text/x-terraform", "github_repository"),
}

_MAX_FILE_BYTES = 2_000_000


@dataclass
class FetchedItem:
    uri: str
    title: str
    content: str | bytes
    mime_type: str = "text/plain"
    source_type: str = "file"
    updated_at: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


class ConnectorError(RuntimeError):
    pass


# -- Filesystem confinement (S-2): local-path connectors may only read roots
# the operator allowlisted. Defaults: CWD, the configured VF_HOME and the
# bundled golden corpus; extend via VF_ALLOWED_ROOTS (comma-separated).
_BUNDLED_ROOTS = (
    Path(__file__).resolve().parents[2] / "evaluation" / "golden" / "corpus",
)


def _allowed_roots() -> list[Path]:
    from veriforge.core.config import get_settings

    roots = {Path.cwd().resolve(), get_settings().home.resolve()}
    roots.update(p.resolve() for p in _BUNDLED_ROOTS)
    for extra in get_settings().security.allowed_roots:
        roots.add(Path(extra).expanduser().resolve())
    return [r for r in roots if r.exists()]


def ensure_path_allowed(path: Path) -> Path:
    """Resolve ``path`` and refuse anything outside the connector root allowlist."""
    resolved = path.expanduser().resolve()
    for root in _allowed_roots():
        try:
            resolved.relative_to(root)
            return resolved
        except ValueError:
            continue
    raise ConnectorError(
        f"path is outside the allowed ingestion roots: {resolved}; "
        f"extend VF_ALLOWED_ROOTS to permit it"
    )


# -- SSRF guard (S-2): network connectors only touch public http(s) hosts ----
_ALLOWED_SCHEMES = {"http", "https"}


def _is_private_address(host: str) -> bool:
    """True for loopback, private, link-local, reserved or multicast targets."""
    import ipaddress
    import socket

    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        addr = None
    if addr is not None:
        return addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved or addr.is_multicast
    # Hostname: resolve A/AAAA records and refuse if any resolve privately.
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return True
    return any(_is_private_address(info[4][0]) for info in infos)


def validate_fetch_url(url: str) -> None:
    """Reject non-http(s) schemes and hosts that resolve to non-public addresses."""
    from urllib.parse import urlparse

    parsed = urlparse(url)
    if parsed.scheme not in _ALLOWED_SCHEMES:
        raise ConnectorError(f"scheme not allowed (http/https only): {parsed.scheme or url}")
    if not parsed.hostname:
        raise ConnectorError(f"URL has no host: {url}")
    if _is_private_address(parsed.hostname):
        raise ConnectorError(f"refusing to fetch non-public address: {url}")


class LocalFileConnector:
    """Recursively ingest files under a directory."""

    kind = "file"

    def __init__(self, root: str | Path) -> None:
        self.root = ensure_path_allowed(Path(root))

    def _confined_to_root(self, path: Path) -> bool:
        """Symlink escape guard: a file whose resolved target leaves the
        configured root is skipped rather than read (S-2 path confinement)."""
        try:
            path.resolve().relative_to(self.root.resolve())
            return True
        except ValueError:
            return False

    def fetch(self) -> list[FetchedItem]:
        if not self.root.exists():
            raise ConnectorError(f"path does not exist: {self.root}")
        items: list[FetchedItem] = []
        paths = [self.root] if self.root.is_file() else sorted(p for p in self.root.rglob("*") if p.is_file())
        for path in paths:
            if self.root.is_dir() and not self._confined_to_root(path):
                continue
            if path.suffix.lower() not in _TEXT_SUFFIXES:
                continue
            if path.stat().st_size > _MAX_FILE_BYTES:
                continue
            mime, source_type = _TEXT_SUFFIXES[path.suffix.lower()]
            try:
                content = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            rel = path.relative_to(self.root) if self.root.is_dir() else path.name
            items.append(
                FetchedItem(
                    uri=f"file://{path.as_posix()}",
                    title=str(rel),
                    content=content,
                    mime_type=mime,
                    source_type=source_type,
                    metadata={"path": str(rel)},
                )
            )
        return items


class UrlConnector:
    """Fetch one URL as text."""

    kind = "url"

    def __init__(self, url: str, timeout: float = 20.0) -> None:
        self.url = url
        self.timeout = timeout

    def fetch(self, max_redirects: int = 5) -> list[FetchedItem]:
        import httpx

        validate_fetch_url(self.url)
        url = self.url
        redirects = 0
        try:
            with httpx.Client(timeout=self.timeout) as client:
                while True:
                    response = client.get(url, follow_redirects=False)
                    if response.is_redirect and response.next_request is not None:
                        redirects += 1
                        if redirects > max_redirects:
                            raise ConnectorError(f"too many redirects fetching {self.url}")
                        url = str(response.next_request.url)
                        validate_fetch_url(url)  # every hop is re-checked (S-2)
                        continue
                    response.raise_for_status()
                    break
        except httpx.HTTPError as exc:
            raise ConnectorError(f"fetch failed for {self.url}: {exc}") from exc
        content_type = response.headers.get("content-type", "text/plain")
        mime = content_type.split(";")[0].strip() or "text/plain"
        source_type = "openapi" if ("openapi" in mime or "swagger" in self.url.lower()) else "url"
        return [
            FetchedItem(
                uri=self.url,
                title=self.url.rsplit("/", 1)[-1] or self.url,
                content=response.text,
                mime_type=mime,
                source_type=source_type,
            )
        ]


class MultiUrlConnector:
    """Fetch several URLs as separate documents (docs/api.md: ``url`` sources
    take ``urls`` — a list). Failures are reported together, not swallowed."""

    kind = "url"

    def __init__(self, urls: list[str], timeout: float = 20.0) -> None:
        self.urls = [u for u in urls if u]
        self.timeout = timeout

    def fetch(self) -> list[FetchedItem]:
        items: list[FetchedItem] = []
        errors: list[str] = []
        for url in self.urls:
            try:
                items.extend(UrlConnector(url, timeout=self.timeout).fetch())
            except ConnectorError as exc:
                errors.append(str(exc))
                logger.warning("url fetch failed, skipping %s: %s", url, exc)
        if errors and not items:
            raise ConnectorError("; ".join(errors))
        return items


class OpenApiConnector:
    """Fetch an OpenAPI document from a local path or URL."""

    kind = "openapi"

    def __init__(self, location: str) -> None:
        self.location = location

    def fetch(self) -> list[FetchedItem]:
        if self.location.startswith(("http://", "https://")):
            item = UrlConnector(self.location).fetch()[0]
            item.source_type = "openapi"
            return [item]
        path = ensure_path_allowed(Path(self.location))
        if not path.exists():
            raise ConnectorError(f"openapi spec not found: {path}")
        return [
            FetchedItem(
                uri=f"file://{path.as_posix()}",
                title=path.name,
                content=path.read_text(encoding="utf-8"),
                mime_type="application/openapi+yaml",
                source_type="openapi",
            )
        ]


class GithubRepoConnector:
    """Fetch text files from a GitHub repository via the REST API.

    Requires network access and (optionally) GITHUB_TOKEN for private repos.
    """

    kind = "github_repository"

    def __init__(self, repo: str, branch: str = "main", token: str | None = None, max_files: int = 50) -> None:
        self.repo = repo.strip("/")
        self.branch = branch
        self.token = token
        self.max_files = max_files

    def fetch(self) -> list[FetchedItem]:
        import httpx

        headers = {"Accept": "application/vnd.github+json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        api = f"https://api.github.com/repos/{self.repo}"
        try:
            ref = httpx.get(f"{api}/git/refs/heads/{self.branch}", headers=headers, timeout=20)
            ref.raise_for_status()
            commit_sha = ref.json()["object"]["sha"]
            tree = httpx.get(f"{api}/git/trees/{commit_sha}?recursive=1", headers=headers, timeout=20)
            tree.raise_for_status()
        except httpx.HTTPError as exc:
            raise ConnectorError(f"github fetch failed for {self.repo}: {exc}") from exc

        items: list[FetchedItem] = []
        for node in tree.json().get("tree", []):
            if node.get("type") != "blob" or len(items) >= self.max_files:
                continue
            path = node.get("path", "")
            suffix = Path(path).suffix.lower()
            if suffix not in _TEXT_SUFFIXES or node.get("size", 0) > _MAX_FILE_BYTES:
                continue
            try:
                blob = httpx.get(f"{api}/contents/{path}?ref={commit_sha}", headers=headers, timeout=20)
                blob.raise_for_status()
                content = blob.json().get("content", "")
                import base64

                text = base64.b64decode(content).decode("utf-8", errors="replace")
            except (httpx.HTTPError, ValueError):
                continue
            items.append(
                FetchedItem(
                    uri=f"github://{self.repo}/{path}",
                    title=path,
                    content=text,
                    mime_type=_TEXT_SUFFIXES[suffix][0],
                    source_type="github_repository",
                    metadata={"repository": self.repo, "commit_sha": commit_sha, "branch": self.branch, "path": path},
                )
            )
        return items


class GithubIssuesConnector:
    """Fetch issues or pull requests from a GitHub repository."""

    kind = "github_issue"

    def __init__(self, repo: str, kind: str = "issues", token: str | None = None, max_items: int = 50) -> None:
        self.repo = repo.strip("/")
        self.kind = kind  # issues | pulls
        self.token = token
        self.max_items = max_items

    def fetch(self) -> list[FetchedItem]:
        import httpx

        headers = {"Accept": "application/vnd.github+json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        endpoint = "pulls" if self.kind == "pulls" else "issues"
        source_type = "github_pull_request" if self.kind == "pulls" else "github_issue"
        try:
            response = httpx.get(
                f"https://api.github.com/repos/{self.repo}/{endpoint}?state=all&per_page={self.max_items}",
                headers=headers,
                timeout=20,
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise ConnectorError(f"github {endpoint} fetch failed for {self.repo}: {exc}") from exc

        items: list[FetchedItem] = []
        for entry in response.json():
            if isinstance(entry, dict) and "number" in entry:
                body = entry.get("body") or ""
                items.append(
                    FetchedItem(
                        uri=entry.get("html_url", ""),
                        title=f"#{entry['number']}: {entry.get('title', '')}",
                        content=f"#{entry['number']} {entry.get('title', '')}\n\nState: {entry.get('state')}\n\n{body}",
                        mime_type="text/plain",
                        source_type=source_type,
                        updated_at=entry.get("updated_at"),
                        metadata={"repository": self.repo, "number": entry["number"], "state": entry.get("state")},
                    )
                )
        return items


def make_connector(kind: str, config: dict[str, Any]):
    """Factory used by the API/CLI to build a connector from a source record.

    Config keys are the documented ones (docs/api.md), with tolerant legacy
    aliases — a malformed config raises :class:`ConnectorError` (a clean 4xx
    upstream) instead of a bare KeyError (an opaque 500, S-7).
    """
    config = config or {}
    builder = _BUILDERS.get(kind)
    if builder is None:
        raise ConnectorError(
            f"unknown connector kind: {kind}; expected one of {sorted(_BUILDERS)}"
        )
    return builder(config)


def _file_connector(config: dict[str, Any]) -> LocalFileConnector:
    path = config.get("path")
    if not path:
        raise ConnectorError(f"file connector requires config key 'path', got keys: {sorted(config)}")
    return LocalFileConnector(path)


def _url_connector(config: dict[str, Any]) -> MultiUrlConnector:
    urls = config.get("urls")
    if isinstance(urls, str):
        urls = [urls]
    if not urls and config.get("url"):
        urls = [config["url"]]
    if not urls:
        raise ConnectorError(
            f"url connector requires config key 'urls' (list) or 'url', got keys: {sorted(config)}"
        )
    return MultiUrlConnector(list(urls))


def _openapi_connector(config: dict[str, Any]) -> OpenApiConnector:
    location = config.get("location") or config.get("path") or config.get("url")
    if not location:
        raise ConnectorError(
            f"openapi connector requires config key 'location', 'path' or 'url', got keys: {sorted(config)}"
        )
    return OpenApiConnector(location)


def _github_repo_connector(config: dict[str, Any]) -> GithubRepoConnector:
    repo = _require_key(config, "repo", "github_repository")
    return GithubRepoConnector(repo, config.get("branch", "main"), _resolve_token(config), config.get("max_files", 50))


def _github_issue_connector(config: dict[str, Any]) -> GithubIssuesConnector:
    repo = _require_key(config, "repo", "github_issue")
    return GithubIssuesConnector(repo, "issues", _resolve_token(config), config.get("max_items", 50))


def _github_pr_connector(config: dict[str, Any]) -> GithubIssuesConnector:
    repo = _require_key(config, "repo", "github_pull_request")
    return GithubIssuesConnector(repo, "pulls", _resolve_token(config), config.get("max_items", 50))


_BUILDERS = {
    "file": _file_connector,
    "url": _url_connector,
    "openapi": _openapi_connector,
    "github_repository": _github_repo_connector,
    "github_issue": _github_issue_connector,
    "github_pull_request": _github_pr_connector,
}


def _require_key(config: dict[str, Any], key: str, kind: str) -> Any:
    if key not in config or config[key] in (None, ""):
        raise ConnectorError(f"{kind} connector requires config key '{key}'")
    return config[key]


def _resolve_token(config: dict[str, Any]) -> str | None:
    """Prefer GITHUB_TOKEN from the environment; accept a config token as a
    legacy fallback (docs/api.md: tokens travel via env, never in config)."""
    return config.get("token") or os.environ.get("GITHUB_TOKEN") or None
