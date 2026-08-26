"""Document parsers: markdown, text, OpenAPI and PDF (spec §7.3)."""

from __future__ import annotations

from dataclasses import dataclass, field

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None  # type: ignore[assignment]


@dataclass
class ParsedSection:
    """A parsed slice of a document with its heading ancestry."""

    text: str
    section_path: list[str] = field(default_factory=list)
    line_start: int | None = None
    line_end: int | None = None


@dataclass
class ParsedDocument:
    title: str
    sections: list[ParsedSection]
    language: str | None = None
    mime_type: str = "text/plain"

    @property
    def full_text(self) -> str:
        return "\n\n".join(s.text for s in self.sections if s.text.strip())


def parse_markdown(text: str, title: str | None = None) -> ParsedDocument:
    """Split markdown into sections tracking the heading stack."""
    sections: list[ParsedSection] = []
    stack: list[tuple[int, str]] = []
    buffer: list[str] = []
    line_start = 1

    def flush(end_line: int) -> None:
        body = "\n".join(buffer).strip()
        if body:
            sections.append(
                ParsedSection(
                    text=body,
                    section_path=[h for _, h in stack] or (["Introduction"] if not title else []),
                    line_start=line_start,
                    line_end=end_line,
                )
            )

    for i, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("#"):
            flush(i - 1)
            level = len(stripped) - len(stripped.lstrip("#"))
            heading = stripped.lstrip("#").strip()
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, heading))
            buffer = [line]
            line_start = i
        else:
            if not buffer:
                line_start = i
            buffer.append(line)
    flush(len(text.splitlines()))

    doc_title = title
    if doc_title is None:
        # First H1 in the text, if any.
        for line in text.splitlines():
            if line.startswith("# "):
                doc_title = line[2:].strip()
                break
    return ParsedDocument(title=doc_title or "untitled", sections=sections, mime_type="text/markdown")


def parse_text(text: str, title: str | None = None) -> ParsedDocument:
    return ParsedDocument(
        title=title or "untitled",
        sections=[ParsedSection(text=text.strip(), section_path=[])],
        mime_type="text/plain",
    )


def parse_openapi(text: str, title: str | None = None) -> ParsedDocument:
    """Render an OpenAPI spec as searchable text sections (one per path)."""
    if yaml is None:
        return parse_text(text, title)
    try:
        spec = yaml.safe_load(text)
    except yaml.YAMLError:
        return parse_text(text, title)
    if not isinstance(spec, dict):
        return parse_text(text, title)

    doc_title = title or (spec.get("info") or {}).get("title") or "API Specification"
    sections: list[ParsedSection] = []
    info = spec.get("info") or {}
    sections.append(
        ParsedSection(
            text=f"API: {doc_title}\nVersion: {info.get('version', '?')}\n{info.get('description', '')}".strip(),
            section_path=["info"],
        )
    )
    for path, methods in (spec.get("paths") or {}).items():
        if not isinstance(methods, dict):
            continue
        for method, op in methods.items():
            if method.lower() not in ("get", "post", "put", "patch", "delete", "head", "options") or not isinstance(op, dict):
                continue
            summary = op.get("summary") or op.get("description") or ""
            params = ", ".join(
                str(p.get("name")) for p in op.get("parameters", []) if isinstance(p, dict)
            )
            body = (
                f"{method.upper()} {path}\n"
                f"Summary: {summary}\n"
                + (f"Parameters: {params}\n" if params else "")
                + f"Operation ID: {op.get('operationId', '-')}"
            )
            sections.append(ParsedSection(text=body.strip(), section_path=["paths", str(path)]))
    return ParsedDocument(title=doc_title, sections=sections, mime_type="application/openapi+yaml")


def parse_pdf(raw: bytes, title: str | None = None) -> ParsedDocument:
    """Parse PDF pages via pypdf when available; one section per page."""
    try:
        import io

        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(raw))
        sections = []
        for i, page in enumerate(reader.pages, start=1):
            sections.append(
                ParsedSection(text=(page.extract_text() or "").strip(), section_path=[f"page {i}"])
            )
        return ParsedDocument(title=title or "pdf document", sections=sections, mime_type="application/pdf")
    except ImportError:
        return ParsedDocument(
            title=title or "pdf document",
            sections=[ParsedSection(text="[PDF support requires the optional 'pdf' extra: pip install veriforge[pdf]]")],
            mime_type="application/pdf",
        )
