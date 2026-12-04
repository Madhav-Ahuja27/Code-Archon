"""Additive multi-language source discovery for mixed-language repositories.

Python remains parsed by the existing AST pipeline. Other source files retain
line-ranged retrieval chunks and gain optional Tree-sitter structural records
when a supported grammar is already available locally.
"""

from __future__ import annotations

import logging
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from archon.ingestion.ast_parser import parse_repository
from archon.ingestion.cross_file_resolver import resolve_unified_relationships
from archon.ingestion.symbols import normalize_parse_result
from archon.ingestion.structural_parser import parse_structural_source

log = logging.getLogger(__name__)

LANGUAGE_EXTENSIONS = {
    ".rs": "Rust",
    ".c": "C",
    ".h": "C/C++",
    ".cc": "C++",
    ".cpp": "C++",
    ".cxx": "C++",
    ".hh": "C++",
    ".hpp": "C++",
    ".hxx": "C++",
    ".cu": "CUDA",
    ".cuh": "CUDA",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".go": "Go",
    ".java": "Java",
    ".kt": "Kotlin",
    ".kts": "Kotlin",
    ".swift": "Swift",
    ".cs": "C#",
    ".php": "PHP",
    ".rb": "Ruby",
    ".scala": "Scala",
    ".sh": "Shell",
    ".bash": "Shell",
    ".lua": "Lua",
    ".ex": "Elixir",
    ".exs": "Elixir",
    ".hs": "Haskell",
    ".ml": "OCaml",
    ".m": "Objective-C",
    ".mm": "Objective-C++",
}

SKIP_DIRS = {
    ".git", ".hg", ".svn", ".venv", "venv", "__pycache__", "node_modules",
    "build", "dist", "target", "out", ".tox", ".mypy_cache", ".pytest_cache",
    ".next", ".turbo", "vendor", "third_party", "third-party",
    "site-packages", "coverage", ".idea", ".vscode", ".cache", "3rdparty", "thirdparty", "external", "generated",
}
MAX_FILE_BYTES = 1_000_000
CHUNK_LINES = 160


def _is_skipped(path: Path) -> bool:
    return any(part in SKIP_DIRS for part in path.parts)


def _read_source(path: Path) -> list[str] | None:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return None
        raw = path.read_bytes()
        if b"\x00" in raw:
            return None
        return raw.decode("utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        return None


def parse_multilanguage_repository(repo_root: Path):
    """Return the unchanged Python parse result plus non-Python source records."""
    root = Path(repo_root).resolve()
    parsed = parse_repository(root)
    source_files = []
    language_counts = Counter()

    for path in sorted(root.rglob("*")):
        if not path.is_file() or _is_skipped(path.relative_to(root)):
            continue
        language = LANGUAGE_EXTENSIONS.get(path.suffix.lower())
        if not language or path.suffix.lower() == ".py":
            continue
        lines = _read_source(path)
        if lines is None:
            continue
        rel = path.relative_to(root).as_posix()
        language_counts[language] += 1
        source_files.append({
            "id": f"{rel}::source",
            "path": rel,
            "language": language,
            "line_count": len(lines),
            "lines": lines,
        })

    # SimpleNamespace keeps every existing ParseResult attribute and model intact.
    combined = SimpleNamespace(
        modules=parsed.modules,
        classes=parsed.classes,
        functions=parsed.functions,
        errors=parsed.errors,
        source_files=source_files,
        language_counts=dict(language_counts),
        python_file_count=len(parsed.modules),
    )
    combined.unified = normalize_parse_result(combined)

    # Structural parsing is additive and optional. When a cached Tree-sitter
    # grammar is available, replace only that file's text-only IR record with
    # syntax-derived declarations and relationships. Python remains untouched.
    for source in source_files:
        parsed_structure = parse_structural_source(
            path=source["path"],
            language=source["language"],
            source="\n".join(source["lines"]),
        )
        if parsed_structure is None:
            continue
        structural_symbols, structural_relationships = parsed_structure
        file_id = source["id"]
        combined.unified.symbols = [
            symbol for symbol in combined.unified.symbols if symbol.id != file_id
        ]
        combined.unified.symbols.extend(structural_symbols)
        combined.unified.relationships.extend(structural_relationships)

    # Resolve only references supported by repository-local import/package
    # context. Ambiguous and external targets remain unresolved.
    combined.resolution_counts = resolve_unified_relationships(combined.unified)
    return combined
