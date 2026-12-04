"""Optional Tree-sitter structural extraction for non-Python source files.

The Python AST pipeline remains untouched. This adapter deliberately supports a
small, explicit first language set and returns no records when its optional
grammar is unavailable, allowing the existing text-index fallback to continue.
"""

from __future__ import annotations

from collections.abc import Iterator

from archon.ingestion.symbols import RelationshipRecord, SymbolRecord

# Keep this list intentionally explicit: a file is only marked structurally
# parsed when a grammar and declaration mapping are both implemented.
GRAMMARS = {
    "C": "c",
    "C++": "cpp",
    "C/C++": "cpp",
    "CUDA": "cuda",
    "Rust": "rust",
}

_DECLARATIONS = {
    "C": {
        "function_definition": "function",
        "struct_specifier": "struct",
        "enum_specifier": "enum",
    },
    "C/C++": {
        "function_definition": "function",
        "class_specifier": "class",
        "struct_specifier": "struct",
        "enum_specifier": "enum",
        "namespace_definition": "namespace",
    },
    "C++": {
        "function_definition": "function",
        "class_specifier": "class",
        "struct_specifier": "struct",
        "enum_specifier": "enum",
        "namespace_definition": "namespace",
    },
    "CUDA": {
        "function_definition": "function",
        "class_specifier": "class",
        "struct_specifier": "struct",
        "enum_specifier": "enum",
        "namespace_definition": "namespace",
    },
    "Rust": {
        "function_item": "function",
        "struct_item": "struct",
        "enum_item": "enum",
        "trait_item": "trait",
        "impl_item": "impl",
        "mod_item": "module",
    },
}

_IDENTIFIER_TYPES = {
    "identifier", "type_identifier", "field_identifier", "namespace_identifier",
    "scoped_identifier", "qualified_identifier", "name",
}
_CALL_TYPES = {"call_expression"}
_IMPORT_TYPES = {"preproc_include", "use_declaration", "import_declaration", "import_statement"}


def _text(node) -> str:
    raw = getattr(node, "text", None)
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return str(raw)


def _walk(node) -> Iterator:
    yield node
    for child in node.children:
        yield from _walk(child)


def _first_identifier(node) -> str | None:
    if node is None:
        return None
    if node.type in _IDENTIFIER_TYPES:
        value = _text(node).strip()
        return value or None
    for child in node.children:
        found = _first_identifier(child)
        if found:
            return found
    return None


def _declaration_name(node, kind: str) -> str | None:
    named = node.child_by_field_name("name")
    if named is not None:
        value = _text(named).strip()
        if value:
            return value
    if kind == "impl":
        target = node.child_by_field_name("type")
        if target is not None:
            return _text(target).strip() or None
    if kind == "function":
        declarator = node.child_by_field_name("declarator")
        return _first_identifier(declarator or node)
    return None


def _call_name(node) -> str | None:
    function = node.child_by_field_name("function")
    return _first_identifier(function)


def _import_name(node) -> str | None:
    value = _text(node).strip()
    if node.type == "preproc_include":
        value = value.removeprefix("#include").strip()
        return value.strip('"<> ') or None
    if node.type == "use_declaration":
        return value.removeprefix("use").rstrip(";").strip() or None
    if node.type in {"import_declaration", "import_statement"}:
        return value.removeprefix("import").removeprefix("from").rstrip(";").strip() or None
    return value or None


def parse_structural_source(
    *, path: str, language: str, source: str
) -> tuple[list[SymbolRecord], list[RelationshipRecord]] | None:
    """Parse one supported source file; None means use text-only indexing.

    Parser availability is checked before loading so repository ingestion never
    triggers an implicit grammar download or network request.
    """
    grammar = GRAMMARS.get(language)
    if grammar is None:
        return None

    try:
        from tree_sitter_language_pack import get_parser, has_parser

        if not has_parser(grammar):
            return None
        parser = get_parser(grammar)
        tree = parser.parse(source)
    except (ImportError, OSError, RuntimeError, ValueError):
        return None
    except Exception:
        # Grammar/native-library errors must not abort an otherwise valid ingest.
        return None

    if tree is None:
        return None

    root = tree.root_node
    file_id = f"{path}::source"
    records = [
        SymbolRecord(
            id=file_id, kind="file", name=path.rsplit("/", 1)[-1],
            language=language, path=path, line_start=1,
            line_end=max(1, len(source.splitlines())),
            extraction_method="tree_sitter",
            confidence=0.8 if root.has_error else 1.0,
            metadata={"structural_parse": True, "syntax_errors": bool(root.has_error)},
        )
    ]
    relationships: list[RelationshipRecord] = []

    def visit(node, parent_id: str, parent_kind: str | None = None) -> None:
        node_kind = _DECLARATIONS[language].get(node.type)
        current_parent = parent_id
        current_kind = parent_kind

        if node_kind:
            name = _declaration_name(node, node_kind)
            if name:
                start = node.start_point.row + 1
                end = node.end_point.row + 1
                kind = node_kind
                if kind == "function" and parent_kind in {"class", "struct", "trait", "impl"}:
                    kind = "method"
                symbol_id = f"{path}::{name}@L{start}"
                record = SymbolRecord(
                    id=symbol_id, kind=kind, name=name, language=language,
                    path=path, line_start=start, line_end=max(start, end),
                    extraction_method="tree_sitter_partial" if root.has_error else "tree_sitter",
                    confidence=0.75 if root.has_error else 0.95,
                    parent_id=parent_id,
                    metadata={"syntax_node": node.type},
                )
                records.append(record)
                relationships.append(RelationshipRecord(
                    source_id=parent_id, target_id=symbol_id, kind="contains",
                    extraction_method="tree_sitter",
                    confidence=record.confidence,
                ))
                current_parent = symbol_id
                current_kind = kind

                # Collect calls only within this declaration, excluding nested declarations.
                def collect_calls(branch) -> None:
                    if branch is not node and branch.type in _DECLARATIONS[language]:
                        return
                    if branch.type in _CALL_TYPES:
                        target = _call_name(branch)
                        if target:
                            relationships.append(RelationshipRecord(
                                source_id=symbol_id, target_name=target, kind="calls",
                                extraction_method="tree_sitter",
                                confidence=0.75 if root.has_error else 0.9,
                            ))
                    for child in branch.children:
                        collect_calls(child)

                collect_calls(node)

        for child in node.children:
            visit(child, current_parent, current_kind)

    visit(root, file_id)

    for node in _walk(root):
        if node.type in _IMPORT_TYPES:
            imported = _import_name(node)
            if imported:
                relationships.append(RelationshipRecord(
                    source_id=file_id, target_name=imported, kind="imports",
                    extraction_method="tree_sitter",
                    confidence=0.75 if root.has_error else 0.9,
                ))

    # Resolve only unambiguous same-file calls. Ambiguous or external names
    # remain unresolved in the IR and are never promoted to graph edges.
    local_functions: dict[str, list[str]] = {}
    for symbol in records:
        if symbol.kind in {"function", "method"}:
            local_functions.setdefault(symbol.name, []).append(symbol.id)
    for relationship in relationships:
        if relationship.kind != "calls" or relationship.target_id:
            continue
        candidates = local_functions.get(relationship.target_name or "", [])
        if len(candidates) == 1:
            relationship.target_id = candidates[0]

    return records, relationships
