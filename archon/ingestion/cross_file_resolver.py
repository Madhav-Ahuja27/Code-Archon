"""Conservative cross-file resolution for the language-neutral symbol graph.

Only repository-local references with a unique target are linked. External,
ambiguous, and unsupported import forms remain unresolved in the IR.
"""
from __future__ import annotations

import posixpath
from collections import defaultdict

from archon.ingestion.symbols import UnifiedParseResult

_TYPE_KINDS = {"class", "struct", "interface", "enum", "trait", "type"}
_CALL_KINDS = {"function", "method"}
_SOURCE_SUFFIXES = (
    ".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hxx", ".cu", ".cuh",
    ".rs", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".java",
    ".kt", ".kts", ".go",
)


def _clean_import(value: str) -> str:
    value = value.strip().strip('"').strip("'").rstrip(";").strip()
    # Drop import clauses while retaining the module path.
    if " from " in value:
        value = value.rsplit(" from ", 1)[-1].strip().strip('"').strip("'")
    return value


def _import_candidates(import_name: str, source_path: str, known_paths: set[str]) -> set[str]:
    """Return exact repository paths that a source import can denote."""
    raw = _clean_import(import_name)
    if not raw or raw.startswith(("http://", "https://")):
        return set()

    candidates: set[str] = set()
    source_dir = posixpath.dirname(source_path)
    normalized = raw.replace("\\", "/")

    # Relative imports and quoted C/C++ includes are resolved from the source
    # directory first, then from repository root.
    if normalized.startswith(("./", "../")):
        candidates.add(posixpath.normpath(posixpath.join(source_dir, normalized)))
        candidates.add(posixpath.normpath(normalized))
    else:
        candidates.add(normalized.lstrip("/"))

    # Rust paths and package-style imports.
    dotted = normalized.replace("::", "/").replace(".", "/")
    for prefix in ("crate/", "self/", "super/"):
        if dotted.startswith(prefix):
            dotted = dotted[len(prefix):]
    candidates.add(dotted)
    candidates.add(dotted.replace("/", "."))

    matches: set[str] = set()
    for candidate in candidates:
        candidate = candidate.removeprefix("./").strip("/")
        if candidate in known_paths:
            matches.add(candidate)
        stem, suffix = posixpath.splitext(candidate)
        if suffix:
            for path in known_paths:
                if path == candidate or path.endswith("/" + candidate):
                    matches.add(path)
        else:
            for ext in _SOURCE_SUFFIXES:
                with_ext = candidate + ext
                if with_ext in known_paths:
                    matches.add(with_ext)
                matches.update(path for path in known_paths if path.endswith("/" + with_ext))

        # Go imports and package imports can denote a directory rather than a
        # file. Accept that directory only when it contains exactly one source
        # file; multi-file packages are intentionally left unresolved here.
        matches.update(
            path for path in known_paths
            if posixpath.dirname(path) == candidate
            or path.endswith("/" + candidate + "/__init__.py")
        )

    # A suffix match is useful for Go module paths (module prefix omitted from
    # the repository), but must still identify exactly one file.
    if not matches and "/" in normalized:
        matches = {path for path in known_paths if path.endswith("/" + normalized)}
        if not matches:
            matches = {
                path for path in known_paths
                if path.endswith("/" + normalized + ".go")
            }
    return matches


def _owning_file(symbol, by_id):
    current = symbol
    seen = set()
    while current is not None and current.id not in seen:
        seen.add(current.id)
        if current.kind == "file":
            return current
        current = by_id.get(current.parent_id)
    return None


def resolve_unified_relationships(unified: UnifiedParseResult) -> dict[str, int]:
    """Resolve unique non-Python imports, calls, and inheritance references.

    Python continues to use its established AST/graph resolver. This function
    is deliberately additive and only mutates target_id on existing IR edges.
    """
    symbols = list(unified.symbols)
    by_id = {symbol.id: symbol for symbol in symbols}
    files = {
        symbol.id: symbol for symbol in symbols
        if symbol.kind == "file" and symbol.language != "Python"
    }
    known_paths = {symbol.path for symbol in files.values()}
    imports_by_file: dict[str, set[str]] = defaultdict(set)
    aliases_by_file: dict[str, dict[str, dict[str, str]]] = defaultdict(dict)
    counts = {"imports": 0, "calls": 0, "inherits": 0, "ambiguous": 0}

    for relationship in unified.relationships:
        if relationship.kind != "imports" or relationship.target_id:
            continue
        source_file = files.get(relationship.source_id)
        if source_file is None or not relationship.target_name:
            continue
        candidates = _import_candidates(
            relationship.target_name, source_file.path, known_paths
        )
        if len(candidates) == 1:
            target_path = next(iter(candidates))
            target_file = next(file for file in files.values() if file.path == target_path)
            relationship.target_id = target_file.id
            relationship.metadata["resolution"] = "unique_repository_import"
            imports_by_file[source_file.id].add(target_file.id)
            aliases = relationship.metadata.get("symbol_aliases", {})
            if isinstance(aliases, dict) and aliases:
                aliases_by_file[source_file.id][target_file.id] = {
                    str(local): str(exported) for local, exported in aliases.items()
                    if local and exported
                }
            counts["imports"] += 1
        elif len(candidates) > 1:
            counts["ambiguous"] += 1

    symbols_by_file_name: dict[tuple[str, str], list] = defaultdict(list)
    for symbol in symbols:
        if symbol.language == "Python" or symbol.kind == "file":
            continue
        owner = _owning_file(symbol, by_id)
        if owner:
            symbols_by_file_name[(owner.id, symbol.name)].append(symbol)

    for relationship in unified.relationships:
        if relationship.target_id or not relationship.target_name:
            continue
        source = by_id.get(relationship.source_id)
        if source is None or source.language == "Python":
            continue
        owner = _owning_file(source, by_id)
        if owner is None:
            continue

        visible_files = {owner.id} | imports_by_file.get(owner.id, set())
        if relationship.kind == "calls":
            allowed = _CALL_KINDS
        elif relationship.kind == "inherits":
            allowed = _TYPE_KINDS
        else:
            continue

        candidates = []
        for file_id in visible_files:
            requested_name = relationship.target_name.split(".")[-1]
            if file_id != owner.id:
                requested_name = aliases_by_file.get(owner.id, {}).get(
                    file_id, {}
                ).get(requested_name, requested_name)
            candidates.extend(
                symbol for symbol in symbols_by_file_name.get(
                    (file_id, requested_name), []
                )
                if symbol.kind in allowed and symbol.id != source.id
            )

        # Go files in the same directory form a package and can refer to each
        # other without an explicit import.
        if not candidates and owner.language == "Go":
            sibling_files = {
                file.id for file in files.values()
                if file.language == "Go"
                and posixpath.dirname(file.path) == posixpath.dirname(owner.path)
            }
            for file_id in sibling_files:
                candidates.extend(
                    symbol for symbol in symbols_by_file_name.get(
                        (file_id, relationship.target_name.split(".")[-1]), []
                    )
                    if symbol.kind in allowed and symbol.id != source.id
                )

        unique = {symbol.id: symbol for symbol in candidates}
        if len(unique) == 1:
            relationship.target_id = next(iter(unique))
            relationship.metadata["resolution"] = "unique_import_scope"
            if relationship.kind in counts:
                counts[relationship.kind] += 1
        elif len(unique) > 1:
            counts["ambiguous"] += 1

    return counts
