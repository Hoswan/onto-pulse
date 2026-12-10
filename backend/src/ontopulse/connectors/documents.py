"""Structure-aware Document connector (Markdown, TXT, PDF, DOCX) with exact anchors."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from docx import Document as DocxDocument
from pypdf import PdfReader

from ontopulse.connectors.base import (
    BaseConnector,
    DiscoveredAsset,
    DiscoveredChunk,
    ProbeResult,
    ScanResult,
)
from ontopulse.core.config import get_settings
from ontopulse.models.enums import AssetKind, DataSourceKind

SUPPORTED_DOC_EXTS = {".md", ".markdown", ".txt", ".pdf", ".docx"}
_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")


def _slugify_heading(text: str) -> str:
    slug = re.sub(r"[^\w\u4e00-\u9fff-]+", "-", text.strip().lower()).strip("-")
    return slug[:64] or "section"


def _split_text_blocks(text: str, max_chars: int = 1200, overlap: int = 120) -> list[str]:
    cleaned = text.strip()
    if not cleaned:
        return []
    if len(cleaned) <= max_chars:
        return [cleaned]

    chunks: list[str] = []
    start = 0
    while start < len(cleaned):
        end = min(start + max_chars, len(cleaned))
        if end < len(cleaned):
            # Prefer paragraph or newline boundary
            nl = cleaned.rfind("\n\n", start + max_chars // 2, end)
            if nl != -1:
                end = nl
            else:
                nl_single = cleaned.rfind("\n", start + max_chars // 2, end)
                if nl_single != -1:
                    end = nl_single
        piece = cleaned[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(cleaned):
            break
        start = max(end - overlap, start + 1)
    return chunks


class DocumentConnector(BaseConnector):
    """Scans local files or directories of MD/TXT/PDF/DOCX with heading & page anchors."""

    kind = DataSourceKind.DOCUMENTS

    def _collect_files(self) -> tuple[Path, list[Path]]:
        root_str = self.config.get("path")
        if not root_str:
            raise ValueError("Document connector requires `path`")
        root = Path(root_str)
        if not root.exists():
            raise FileNotFoundError(f"Document path does not exist: {root}")

        max_bytes = get_settings().max_file_size_mb * 1024 * 1024
        allowed_exts = set(self.scope_filter.get("extensions", SUPPORTED_DOC_EXTS))

        if root.is_file():
            return root.parent, [root] if root.suffix.lower() in allowed_exts else []

        files: list[Path] = []
        for p in sorted(root.rglob("*")):
            if not p.is_file():
                continue
            if any(part.startswith(".") for part in p.relative_to(root).parts):
                continue
            if p.suffix.lower() not in allowed_exts:
                continue
            if p.stat().st_size > max_bytes:
                continue
            files.append(p)
        return root, files

    def test_connection(self) -> tuple[bool, str, dict[str, Any]]:
        try:
            _root, files = self._collect_files()
            return True, "Document path accessible", {"file_count": len(files)}
        except Exception as exc:
            return False, f"Document path check failed: {exc}", {}

    def _parse_markdown(self, rel_path: str, text: str) -> list[tuple[str, int | None, str, str]]:
        """Return list of `(heading_path, page_number, anchor, body)` sections."""
        sections: list[tuple[str, int | None, str, str]] = []
        heading_stack: list[tuple[int, str]] = []
        buf: list[str] = []

        def flush() -> None:
            body = "\n".join(buf).strip()
            if not body:
                return
            h_path = " > ".join(h for _, h in heading_stack) or "root"
            sec_slug = _slugify_heading(heading_stack[-1][1] if heading_stack else "root")
            sections.append((h_path, None, f"doc:{rel_path}#sec-{sec_slug}", body))

        for line in text.splitlines():
            m = _MD_HEADING_RE.match(line)
            if m:
                flush()
                buf.clear()
                level = len(m.group(1))
                title = m.group(2).strip()
                while heading_stack and heading_stack[-1][0] >= level:
                    heading_stack.pop()
                heading_stack.append((level, title))
            else:
                buf.append(line)
        flush()
        return sections

    def _parse_pdf(self, rel_path: str, file_path: Path) -> list[tuple[str, int | None, str, str]]:
        reader = PdfReader(str(file_path))
        sections: list[tuple[str, int | None, str, str]] = []
        for idx, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if text:
                sections.append((f"Page {idx}", idx, f"doc:{rel_path}#p.{idx}", text))
        return sections

    def _parse_docx(self, rel_path: str, file_path: Path) -> list[tuple[str, int | None, str, str]]:
        doc = DocxDocument(str(file_path))
        sections: list[tuple[str, int | None, str, str]] = []
        current_heading = "root"
        buf: list[str] = []

        def flush() -> None:
            body = "\n".join(buf).strip()
            if body:
                sections.append(
                    (current_heading, None, f"doc:{rel_path}#sec-{_slugify_heading(current_heading)}", body)
                )

        for para in doc.paragraphs:
            style_name = (para.style.name if para.style else "") or ""
            txt = para.text.strip()
            if not txt:
                continue
            if style_name.startswith("Heading"):
                flush()
                buf.clear()
                current_heading = txt
            else:
                buf.append(txt)

        # Also extract markdown-like table representations so specs in tables are captured
        for t_idx, table in enumerate(doc.tables, start=1):
            rows_md = []
            for row in table.rows:
                cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                rows_md.append("| " + " | ".join(cells) + " |")
            if rows_md:
                buf.append(f"\n[Table {t_idx}]\n" + "\n".join(rows_md))

        flush()
        return sections

    def scan(self) -> ScanResult:
        root, files = self._collect_files()
        result = ScanResult()
        acl_tags = list(self.scope_filter.get("acl_tags", []))

        for fpath in files:
            rel_path = fpath.relative_to(root).as_posix()
            ext = fpath.suffix.lower()
            doc_qname = f"doc:{rel_path}"

            try:
                if ext in {".md", ".markdown", ".txt"}:
                    raw_text = fpath.read_text(encoding="utf-8", errors="replace")
                    sections = (
                        self._parse_markdown(rel_path, raw_text)
                        if ext in {".md", ".markdown"}
                        else [("root", None, f"doc:{rel_path}#root", raw_text)]
                    )
                elif ext == ".pdf":
                    sections = self._parse_pdf(rel_path, fpath)
                elif ext == ".docx":
                    sections = self._parse_docx(rel_path, fpath)
                else:
                    continue
            except Exception as exc:
                result.warnings.append(f"Failed to parse document {rel_path}: {exc}")
                continue

            total_chars = sum(len(body) for _, _, _, body in sections)
            result.assets.append(
                DiscoveredAsset(
                    kind=AssetKind.DOCUMENT,
                    name=fpath.name,
                    qualified_name=doc_qname,
                    source_anchor=doc_qname,
                    description=f"Document ({ext}) with {len(sections)} sections",
                    metadata={
                        "relative_path": rel_path,
                        "extension": ext,
                        "size_bytes": fpath.stat().st_size,
                    },
                    stats={"section_count": len(sections), "char_count": total_chars},
                )
            )

            chunk_idx = 0
            for sec_idx, (heading_path, page_num, anchor, body) in enumerate(sections):
                sec_qname = f"{doc_qname}#s{sec_idx}"
                result.assets.append(
                    DiscoveredAsset(
                        kind=AssetKind.DOC_SECTION,
                        name=heading_path,
                        qualified_name=sec_qname,
                        parent_qualified_name=doc_qname,
                        source_anchor=anchor,
                        description=body[:240],
                        metadata={"heading_path": heading_path, "page_number": page_num},
                        stats={"char_count": len(body)},
                    )
                )
                for piece in _split_text_blocks(body):
                    result.chunks.append(
                        DiscoveredChunk(
                            asset_qualified_name=doc_qname,
                            chunk_index=chunk_idx,
                            heading_path=heading_path,
                            source_anchor=anchor,
                            content=piece,
                            page_number=page_num,
                            acl_tags=acl_tags,
                        )
                    )
                    chunk_idx += 1

        return result

    def probe(self, action: str, params: dict[str, Any]) -> ProbeResult:
        if action != "search_text":
            return ProbeResult(ok=False, summary=f"Unsupported document probe action: {action}")

        keyword = str(params.get("query", "")).strip().lower()
        if not keyword:
            return ProbeResult(ok=False, summary="Missing `query` parameter")

        scan_res = self.scan()
        matches = []
        for ch in scan_res.chunks:
            if keyword in ch.content.lower() or keyword in ch.heading_path.lower():
                matches.append(
                    {
                        "source_anchor": ch.source_anchor,
                        "heading_path": ch.heading_path,
                        "snippet": ch.content[:400],
                    }
                )
                if len(matches) >= int(params.get("limit", 10)):
                    break

        return ProbeResult(
            ok=True,
            summary=f"Found {len(matches)} matching document passages for '{keyword}'",
            data=matches,
            source_anchor=matches[0]["source_anchor"] if matches else "",
        )
