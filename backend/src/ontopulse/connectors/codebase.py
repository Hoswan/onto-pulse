"""Tree-sitter + SQLGlot Codebase Connector for deep domain & business logic mining.

Extracts:
- ORM / Domain Models (SQLAlchemy, Django, Pydantic, TypeORM/TS, Java @Entity, Go structs)
- Enums & Status Codes (decoding opaque DB integer/string flags with line anchors)
- SQL / dbt Models (referenced tables, JOIN relationships, WHERE default filters via sqlglot)
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

import sqlglot
import tree_sitter_go
import tree_sitter_java
import tree_sitter_javascript
import tree_sitter_python
import tree_sitter_typescript
from sqlglot import exp as sql_exp
from tree_sitter import Language, Node, Parser

from ontopulse.connectors.base import (
    BaseConnector,
    DiscoveredAsset,
    DiscoveredChunk,
    ProbeResult,
    ScanResult,
)
from ontopulse.core.config import get_settings
from ontopulse.models.enums import AssetKind, DataSourceKind

IGNORED_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    "dist",
    "build",
    "target",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".next",
}

EXT_TO_LANG: dict[str, str] = {
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".go": "go",
    ".java": "java",
    ".sql": "sql",
}

_JINJA_BLOCK_RE = re.compile(r"\{\{.*?\}\}|\{%.*?%\}", re.DOTALL)
_TABLENAME_RE = re.compile(r"""__tablename__\s*=\s*['"]([^'"]+)['"]""")
_JAVA_TABLE_RE = re.compile(r"""@Table\s*\([^)]*name\s*=\s*["']([^"']+)["']""")
_TS_ENTITY_RE = re.compile(r"""@Entity\s*\(\s*['"]([^'"]+)['"]\s*\)""")


def _build_parser(lang_name: str) -> Parser:
    if lang_name == "python":
        lang = Language(tree_sitter_python.language())
    elif lang_name == "typescript":
        lang = Language(tree_sitter_typescript.language_typescript())
    elif lang_name == "javascript":
        lang = Language(tree_sitter_javascript.language())
    elif lang_name == "go":
        lang = Language(tree_sitter_go.language())
    elif lang_name == "java":
        lang = Language(tree_sitter_java.language())
    else:
        raise ValueError(f"Unsupported Tree-sitter language: {lang_name}")
    return Parser(lang)


def _node_text(node: Node, src: bytes) -> str:
    return src[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _line_span(node: Node) -> tuple[int, int]:
    return node.start_point[0] + 1, node.end_point[0] + 1


def _detect_git_sha(root: Path) -> str:
    try:
        out = subprocess.check_output(
            ["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL,
            timeout=3,
        )
        return out.decode("utf-8").strip() or "local"
    except Exception:
        return "local"


class CodebaseConnector(BaseConnector):
    """AST-powered codebase semantic extractor using Tree-sitter and SQLGlot."""

    kind = DataSourceKind.CODEBASE

    def _resolve_root(self) -> Path:
        """Resolve local path or shallow-clone/pull a remote Git URL into persistent repo cache."""
        if path_str := self.config.get("path"):
            root = Path(str(path_str))
            if not root.exists() or not root.is_dir():
                raise FileNotFoundError(f"Codebase directory does not exist: {root}")
            return root

        git_url = str(self.config.get("git_url") or "").strip()
        if not git_url:
            raise ValueError("Codebase connector requires either `path` or `git_url`")

        import base64
        import hashlib

        repo_hash = hashlib.sha256(git_url.encode("utf-8")).hexdigest()[:16]
        cache_dir = Path(get_settings().data_dir) / "repos" / repo_hash
        cache_dir.parent.mkdir(parents=True, exist_ok=True)

        branch = str(self.config.get("branch") or "").strip()
        token = str(self.config.get("token") or "").strip()
        git_prefix = ["git"]
        if token:
            b64 = base64.b64encode(f"oauth2:{token}".encode()).decode("ascii")
            git_prefix.extend(["-c", f"http.extraHeader=Authorization: Basic {b64}"])

        if (cache_dir / ".git").exists():
            subprocess.run(
                [*git_prefix, "-C", str(cache_dir), "pull", "--ff-only"],
                check=False,
                capture_output=True,
                timeout=60,
            )
        else:
            cmd = [*git_prefix, "clone", "--depth", "1"]
            if branch:
                cmd.extend(["--branch", branch])
            cmd.extend([git_url, str(cache_dir)])
            proc = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=120)
            if proc.returncode != 0:
                raise RuntimeError(f"git clone failed: {proc.stderr.strip()}")
        return cache_dir

    def _collect_files(self) -> tuple[Path, list[Path]]:
        root = self._resolve_root()

        max_bytes = min(get_settings().max_file_size_mb, 5) * 1024 * 1024
        extra_ignore = set(self.scope_filter.get("ignore_dirs", []))
        ignored = IGNORED_DIRS | extra_ignore

        files: list[Path] = []
        for p in sorted(root.rglob("*")):
            if not p.is_file():
                continue
            rel_parts = p.relative_to(root).parts
            if any(part in ignored for part in rel_parts):
                continue
            if p.suffix.lower() not in EXT_TO_LANG:
                continue
            if p.stat().st_size > max_bytes:
                continue
            files.append(p)
        return root, files

    def test_connection(self) -> tuple[bool, str, dict[str, Any]]:
        try:
            root, files = self._collect_files()
            sha = _detect_git_sha(root)
            lang_counts: dict[str, int] = {}
            for f in files:
                lang = EXT_TO_LANG[f.suffix.lower()]
                lang_counts[lang] = lang_counts.get(lang, 0) + 1
            return True, "Codebase accessible", {"git_sha": sha, "file_count": len(files), "languages": lang_counts}
        except Exception as exc:
            return False, f"Codebase check failed: {exc}", {}

    def _extract_python(
        self,
        repo_label: str,
        sha: str,
        rel_path: str,
        file_qname: str,
        src_bytes: bytes,
        result: ScanResult,
    ) -> None:
        parser = _build_parser("python")
        tree = parser.parse(src_bytes)

        def walk(node: Node) -> None:
            if node.type == "class_definition":
                name_node = node.child_by_field_name("name")
                bases_node = node.child_by_field_name("superclasses")
                body_node = node.child_by_field_name("body")
                if name_node is None or body_node is None:
                    return

                cls_name = _node_text(name_node, src_bytes)
                bases_text = _node_text(bases_node, src_bytes) if bases_node else ""
                cls_text = _node_text(node, src_bytes)
                l_start, l_end = _line_span(node)
                anchor = f"repo:{repo_label}@{sha}:{rel_path}#L{l_start}-L{l_end}"

                # 1. Detect Enum classes
                is_enum = any(tok in bases_text for tok in ("Enum", "IntEnum", "StrEnum"))
                if is_enum:
                    members: dict[str, Any] = {}
                    for stmt in body_node.children:
                        stmt_txt = _node_text(stmt, src_bytes).strip()
                        if "=" in stmt_txt and not stmt_txt.startswith(("def ", "@", "#")):
                            parts = stmt_txt.split("=", 1)
                            m_key = parts[0].strip().split(":")[0].strip()
                            m_val_and_comment = parts[1].strip()
                            comment = ""
                            if "#" in m_val_and_comment:
                                m_val, comment = m_val_and_comment.split("#", 1)
                                m_val = m_val.strip().strip("'\"")
                                comment = comment.strip()
                            else:
                                m_val = m_val_and_comment.strip().strip("'\"")
                            if m_key.isidentifier():
                                members[m_key] = {"value": m_val, "comment": comment}

                    qname = f"{file_qname}::{cls_name}"
                    result.assets.append(
                        DiscoveredAsset(
                            kind=AssetKind.CODE_ENUM,
                            name=cls_name,
                            qualified_name=qname,
                            parent_qualified_name=file_qname,
                            source_anchor=anchor,
                            description=f"Python Enum {cls_name} with {len(members)} members",
                            metadata={
                                "language": "python",
                                "bases": bases_text,
                                "members": members,
                                "line_start": l_start,
                                "line_end": l_end,
                            },
                        )
                    )
                    result.chunks.append(
                        DiscoveredChunk(
                            asset_qualified_name=file_qname,
                            chunk_index=l_start,
                            heading_path=f"{rel_path} > enum {cls_name}",
                            source_anchor=anchor,
                            content=cls_text[:2000],
                        )
                    )
                    return

                # 2. Detect ORM / Domain Models (SQLAlchemy, Django, Pydantic, Dataclass)
                tbl_match = _TABLENAME_RE.search(cls_text)
                is_orm = bool(tbl_match) or any(
                    tok in bases_text for tok in ("Base", "Model", "BaseModel", "SQLModel", "DeclarativeBase")
                )
                if is_orm:
                    fields: list[dict[str, Any]] = []
                    orm_fks: list[dict[str, Any]] = []
                    orm_relationships: list[dict[str, Any]] = []
                    _fk_re = re.compile(
                        r"""(?:ForeignKey\(\s*|foreign_key\s*=\s*)['"]([^'"]+)['"]"""
                    )
                    _dj_fk_re = re.compile(
                        r"""(?:models\.)?(?:ForeignKey|OneToOneField)\(\s*['"]?([A-Za-z_][A-Za-z0-9_.]*)['"]?"""
                    )
                    _rel_re = re.compile(
                        r"""relationship\(\s*['"]([A-Za-z_][A-Za-z0-9_]*)['"]([^)]*)\)""",
                        re.DOTALL,
                    )
                    _rel_fk_col_re = re.compile(
                        r"""foreign_keys\s*=\s*[\[\('"]*([A-Za-z0-9_.]+)"""
                    )

                    for stmt in body_node.children:
                        stmt_txt = _node_text(stmt, src_bytes).strip()
                        if stmt_txt.startswith(("def ", "@", "#", '"', "'", "__")):
                            continue
                        if ":" in stmt_txt or "=" in stmt_txt:
                            field_name = re.split(r"[:=]", stmt_txt, maxsplit=1)[0].strip()
                            if field_name.isidentifier() and not field_name.startswith("_"):
                                fields.append({"name": field_name, "declaration": stmt_txt[:180]})

                                # SQLAlchemy / SQLModel ForeignKey("table.column")
                                fk_m = _fk_re.search(stmt_txt)
                                if fk_m:
                                    ref = fk_m.group(1).strip()
                                    parts = ref.split(".")
                                    if len(parts) >= 2:
                                        orm_fks.append(
                                            {
                                                "column": field_name,
                                                "target_table": parts[-2],
                                                "target_column": parts[-1],
                                                "raw_ref": ref,
                                            }
                                        )
                                else:
                                    dj_m = _dj_fk_re.search(stmt_txt)
                                    if dj_m and "ForeignKey(" in stmt_txt and "." not in dj_m.group(1):
                                        orm_fks.append(
                                            {
                                                "column": field_name,
                                                "target_model": dj_m.group(1),
                                                "target_column": "id",
                                            }
                                        )

                                # SQLAlchemy relationship("TargetModel", foreign_keys=[...])
                                rel_m = _rel_re.search(stmt_txt)
                                if rel_m:
                                    target_model = rel_m.group(1).strip()
                                    rel_args = rel_m.group(2) or ""
                                    fk_col_m = _rel_fk_col_re.search(rel_args)
                                    fk_col = fk_col_m.group(1).split(".")[-1] if fk_col_m else ""
                                    orm_relationships.append(
                                        {
                                            "attr": field_name,
                                            "target_model": target_model,
                                            "foreign_key": fk_col,
                                        }
                                    )

                    mapped_table = tbl_match.group(1) if tbl_match else None
                    qname = f"{file_qname}::{cls_name}"
                    result.assets.append(
                        DiscoveredAsset(
                            kind=AssetKind.ORM_MODEL,
                            name=cls_name,
                            qualified_name=qname,
                            parent_qualified_name=file_qname,
                            source_anchor=anchor,
                            description=f"Python Model {cls_name}" + (f" -> table `{mapped_table}`" if mapped_table else ""),
                            metadata={
                                "language": "python",
                                "bases": bases_text,
                                "mapped_table": mapped_table,
                                "fields": fields,
                                "foreign_keys": orm_fks,
                                "relationships": orm_relationships,
                                "line_start": l_start,
                                "line_end": l_end,
                            },
                        )
                    )
                    result.chunks.append(
                        DiscoveredChunk(
                            asset_qualified_name=file_qname,
                            chunk_index=l_start,
                            heading_path=f"{rel_path} > model {cls_name}",
                            source_anchor=anchor,
                            content=cls_text[:2500],
                        )
                    )
                    return

                # 3. Business Service classes (contain rules / state transitions)
                if any(k in cls_name.lower() for k in ("service", "manager", "engine", "rule", "workflow", "policy")):
                    methods: list[str] = []
                    for stmt in body_node.children:
                        if stmt.type in ("function_definition", "decorated_definition"):
                            fn = stmt.child_by_field_name("definition") if stmt.type == "decorated_definition" else stmt
                            if fn is not None:
                                fn_name = fn.child_by_field_name("name")
                                if fn_name is not None:
                                    methods.append(_node_text(fn_name, src_bytes))
                    qname = f"{file_qname}::{cls_name}"
                    result.assets.append(
                        DiscoveredAsset(
                            kind=AssetKind.SERVICE_RULE,
                            name=cls_name,
                            qualified_name=qname,
                            parent_qualified_name=file_qname,
                            source_anchor=anchor,
                            description=f"Business service {cls_name} with methods: {', '.join(methods[:10])}",
                            metadata={
                                "language": "python",
                                "methods": methods,
                                "line_start": l_start,
                                "line_end": l_end,
                            },
                        )
                    )
                    result.chunks.append(
                        DiscoveredChunk(
                            asset_qualified_name=file_qname,
                            chunk_index=l_start,
                            heading_path=f"{rel_path} > service {cls_name}",
                            source_anchor=anchor,
                            content=cls_text[:3000],
                        )
                    )
                    return

            for child in node.children:
                walk(child)

        walk(tree.root_node)

    def _extract_ts_js(
        self,
        lang_name: str,
        repo_label: str,
        sha: str,
        rel_path: str,
        file_qname: str,
        src_bytes: bytes,
        result: ScanResult,
    ) -> None:
        parser = _build_parser(lang_name)
        tree = parser.parse(src_bytes)

        def walk(node: Node) -> None:
            if node.type == "enum_declaration":
                name_node = node.child_by_field_name("name")
                if name_node:
                    e_name = _node_text(name_node, src_bytes)
                    l_start, l_end = _line_span(node)
                    anchor = f"repo:{repo_label}@{sha}:{rel_path}#L{l_start}-L{l_end}"
                    body_txt = _node_text(node, src_bytes)
                    result.assets.append(
                        DiscoveredAsset(
                            kind=AssetKind.CODE_ENUM,
                            name=e_name,
                            qualified_name=f"{file_qname}::{e_name}",
                            parent_qualified_name=file_qname,
                            source_anchor=anchor,
                            description=f"TypeScript Enum {e_name}",
                            metadata={"language": lang_name, "snippet": body_txt[:1000], "line_start": l_start, "line_end": l_end},
                        )
                    )
                    result.chunks.append(
                        DiscoveredChunk(
                            asset_qualified_name=file_qname,
                            chunk_index=l_start,
                            heading_path=f"{rel_path} > enum {e_name}",
                            source_anchor=anchor,
                            content=body_txt[:2000],
                        )
                    )
            elif node.type in ("class_declaration", "interface_declaration"):
                name_node = node.child_by_field_name("name")
                if name_node:
                    c_name = _node_text(name_node, src_bytes)
                    l_start, l_end = _line_span(node)
                    anchor = f"repo:{repo_label}@{sha}:{rel_path}#L{l_start}-L{l_end}"
                    body_txt = _node_text(node, src_bytes)
                    ent_match = _TS_ENTITY_RE.search(body_txt)
                    kind = AssetKind.ORM_MODEL if ent_match or node.type == "interface_declaration" else AssetKind.SERVICE_RULE
                    result.assets.append(
                        DiscoveredAsset(
                            kind=kind,
                            name=c_name,
                            qualified_name=f"{file_qname}::{c_name}",
                            parent_qualified_name=file_qname,
                            source_anchor=anchor,
                            description=f"{lang_name} {node.type} {c_name}",
                            metadata={
                                "language": lang_name,
                                "mapped_table": ent_match.group(1) if ent_match else None,
                                "line_start": l_start,
                                "line_end": l_end,
                            },
                        )
                    )
            for child in node.children:
                walk(child)

        walk(tree.root_node)

    def _extract_go(
        self,
        repo_label: str,
        sha: str,
        rel_path: str,
        file_qname: str,
        src_bytes: bytes,
        result: ScanResult,
    ) -> None:
        parser = _build_parser("go")
        tree = parser.parse(src_bytes)

        def walk(node: Node) -> None:
            if node.type == "type_spec":
                name_node = node.child_by_field_name("name")
                type_node = node.child_by_field_name("type")
                if name_node and type_node and type_node.type == "struct_type":
                    s_name = _node_text(name_node, src_bytes)
                    l_start, l_end = _line_span(node)
                    anchor = f"repo:{repo_label}@{sha}:{rel_path}#L{l_start}-L{l_end}"
                    body_txt = _node_text(node, src_bytes)
                    result.assets.append(
                        DiscoveredAsset(
                            kind=AssetKind.ORM_MODEL,
                            name=s_name,
                            qualified_name=f"{file_qname}::{s_name}",
                            parent_qualified_name=file_qname,
                            source_anchor=anchor,
                            description=f"Go struct {s_name}",
                            metadata={"language": "go", "snippet": body_txt[:1200], "line_start": l_start, "line_end": l_end},
                        )
                    )
            for child in node.children:
                walk(child)

        walk(tree.root_node)

    def _extract_java(
        self,
        repo_label: str,
        sha: str,
        rel_path: str,
        file_qname: str,
        src_bytes: bytes,
        result: ScanResult,
    ) -> None:
        parser = _build_parser("java")
        tree = parser.parse(src_bytes)

        def walk(node: Node) -> None:
            if node.type == "enum_declaration":
                name_node = node.child_by_field_name("name")
                if name_node:
                    e_name = _node_text(name_node, src_bytes)
                    l_start, l_end = _line_span(node)
                    anchor = f"repo:{repo_label}@{sha}:{rel_path}#L{l_start}-L{l_end}"
                    result.assets.append(
                        DiscoveredAsset(
                            kind=AssetKind.CODE_ENUM,
                            name=e_name,
                            qualified_name=f"{file_qname}::{e_name}",
                            parent_qualified_name=file_qname,
                            source_anchor=anchor,
                            description=f"Java Enum {e_name}",
                            metadata={"language": "java", "line_start": l_start, "line_end": l_end},
                        )
                    )
            elif node.type == "class_declaration":
                name_node = node.child_by_field_name("name")
                if name_node:
                    c_name = _node_text(name_node, src_bytes)
                    l_start, l_end = _line_span(node)
                    anchor = f"repo:{repo_label}@{sha}:{rel_path}#L{l_start}-L{l_end}"
                    body_txt = _node_text(node, src_bytes)
                    tbl_m = _JAVA_TABLE_RE.search(body_txt)
                    kind = AssetKind.ORM_MODEL if tbl_m or "@Entity" in body_txt else AssetKind.SERVICE_RULE
                    result.assets.append(
                        DiscoveredAsset(
                            kind=kind,
                            name=c_name,
                            qualified_name=f"{file_qname}::{c_name}",
                            parent_qualified_name=file_qname,
                            source_anchor=anchor,
                            description=f"Java class {c_name}",
                            metadata={
                                "language": "java",
                                "mapped_table": tbl_m.group(1) if tbl_m else None,
                                "line_start": l_start,
                                "line_end": l_end,
                            },
                        )
                    )
            for child in node.children:
                walk(child)

        walk(tree.root_node)

    def _extract_sql(
        self,
        repo_label: str,
        sha: str,
        rel_path: str,
        file_qname: str,
        sql_text: str,
        result: ScanResult,
    ) -> None:
        # Strip dbt Jinja templating minimally so sqlglot can still parse table/join structure
        cleaned = _JINJA_BLOCK_RE.sub("__dbt_ref__", sql_text)
        tables: set[str] = set()
        joins: list[dict[str, str]] = []
        where_clauses: list[str] = []

        try:
            statements = sqlglot.parse(cleaned)
        except Exception as exc:
            result.warnings.append(f"SQLGlot parse warning in {rel_path}: {exc}")
            return

        for stmt in statements:
            if stmt is None:
                continue
            for tbl in stmt.find_all(sql_exp.Table):
                if tbl.name and tbl.name != "__dbt_ref__":
                    full = f"{tbl.db}.{tbl.name}" if tbl.db else tbl.name
                    tables.add(full)
            for join in stmt.find_all(sql_exp.Join):
                on_expr = join.args.get("on")
                joins.append(
                    {
                        "target": join.this.sql() if join.this else "",
                        "on": on_expr.sql() if on_expr else "",
                    }
                )
            for where in stmt.find_all(sql_exp.Where):
                where_clauses.append(where.this.sql() if where.this else "")

        model_name = Path(rel_path).stem
        line_count = max(len(sql_text.splitlines()), 1)
        anchor = f"repo:{repo_label}@{sha}:{rel_path}#L1-L{line_count}"
        result.assets.append(
            DiscoveredAsset(
                kind=AssetKind.SQL_MODEL,
                name=model_name,
                qualified_name=f"{file_qname}::{model_name}",
                parent_qualified_name=file_qname,
                source_anchor=anchor,
                description=f"SQL model referencing tables: {', '.join(sorted(tables))}",
                metadata={
                    "language": "sql",
                    "referenced_tables": sorted(tables),
                    "joins": joins,
                    "where_filters": where_clauses,
                    "sql_text": sql_text[:4000],
                },
            )
        )
        result.chunks.append(
            DiscoveredChunk(
                asset_qualified_name=file_qname,
                chunk_index=0,
                heading_path=f"{rel_path} > sql {model_name}",
                source_anchor=anchor,
                content=sql_text[:3000],
            )
        )

    def scan(self) -> ScanResult:
        root, files = self._collect_files()
        sha = _detect_git_sha(root)
        repo_label = str(self.config.get("name") or root.name)
        repo_qname = f"repo:{repo_label}"
        result = ScanResult()

        result.assets.append(
            DiscoveredAsset(
                kind=AssetKind.CODE_REPO,
                name=repo_label,
                qualified_name=repo_qname,
                source_anchor=f"{repo_qname}@{sha}",
                metadata={"path": str(root), "git_sha": sha},
                stats={"file_count": len(files)},
            )
        )

        for fpath in files:
            rel_path = fpath.relative_to(root).as_posix()
            lang = EXT_TO_LANG[fpath.suffix.lower()]
            file_qname = f"{repo_qname}:{rel_path}"

            try:
                src_bytes = fpath.read_bytes()
            except Exception as exc:
                result.warnings.append(f"Could not read {rel_path}: {exc}")
                continue

            result.assets.append(
                DiscoveredAsset(
                    kind=AssetKind.CODE_FILE,
                    name=fpath.name,
                    qualified_name=file_qname,
                    parent_qualified_name=repo_qname,
                    source_anchor=f"{repo_qname}@{sha}:{rel_path}",
                    metadata={"language": lang, "relative_path": rel_path},
                    stats={"size_bytes": len(src_bytes), "line_count": src_bytes.count(b"\n") + 1},
                )
            )

            try:
                if lang == "python":
                    self._extract_python(repo_label, sha, rel_path, file_qname, src_bytes, result)
                elif lang in ("typescript", "javascript"):
                    self._extract_ts_js(lang, repo_label, sha, rel_path, file_qname, src_bytes, result)
                elif lang == "go":
                    self._extract_go(repo_label, sha, rel_path, file_qname, src_bytes, result)
                elif lang == "java":
                    self._extract_java(repo_label, sha, rel_path, file_qname, src_bytes, result)
                elif lang == "sql":
                    self._extract_sql(
                        repo_label, sha, rel_path, file_qname, src_bytes.decode("utf-8", errors="replace"), result
                    )
            except Exception as exc:
                result.warnings.append(f"AST extraction warning in {rel_path}: {exc}")

        return result

    def probe(self, action: str, params: dict[str, Any]) -> ProbeResult:
        if action != "grep":
            return ProbeResult(ok=False, summary=f"Unsupported codebase probe action: {action}")

        pattern = str(params.get("query", "")).strip()
        if not pattern:
            return ProbeResult(ok=False, summary="Missing `query` parameter")

        root, files = self._collect_files()
        sha = _detect_git_sha(root)
        repo_label = str(self.config.get("name") or root.name)
        limit = min(int(params.get("limit", 15)), 50)

        hits: list[dict[str, Any]] = []
        regex = re.compile(re.escape(pattern), re.IGNORECASE)
        for fpath in files:
            rel_path = fpath.relative_to(root).as_posix()
            lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines()
            for idx, line in enumerate(lines, start=1):
                if regex.search(line):
                    ctx_start = max(idx - 2, 1)
                    ctx_end = min(idx + 2, len(lines))
                    snippet = "\n".join(lines[ctx_start - 1 : ctx_end])
                    hits.append(
                        {
                            "source_anchor": f"repo:{repo_label}@{sha}:{rel_path}#L{ctx_start}-L{ctx_end}",
                            "file": rel_path,
                            "line": idx,
                            "snippet": snippet,
                        }
                    )
                    if len(hits) >= limit:
                        break
            if len(hits) >= limit:
                break

        return ProbeResult(
            ok=True,
            summary=f"Found {len(hits)} code references matching '{pattern}'",
            data=hits,
            source_anchor=hits[0]["source_anchor"] if hits else "",
        )
