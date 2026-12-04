"""Optional Tree-sitter structural extraction for non-Python source files.

The Python AST pipeline remains untouched. Unsupported or unavailable grammars
fall back to the existing text-index path without network access.
"""

from __future__ import annotations

from collections.abc import Iterator
import re

from archon.ingestion.symbols import RelationshipRecord, SymbolRecord

GRAMMARS = {
    "C": "c", "C++": "cpp", "C/C++": "cpp", "CUDA": "cuda", "Rust": "rust",
    "JavaScript": "javascript", "TypeScript": "typescript",
    "Java": "java", "Kotlin": "kotlin", "Go": "go",
}

_DECLARATIONS = {
    "C": {"function_definition": "function", "struct_specifier": "struct", "enum_specifier": "enum"},
    "C/C++": {"function_definition": "function", "class_specifier": "class", "struct_specifier": "struct", "enum_specifier": "enum", "namespace_definition": "namespace"},
    "C++": {"function_definition": "function", "class_specifier": "class", "struct_specifier": "struct", "enum_specifier": "enum", "namespace_definition": "namespace"},
    "CUDA": {"function_definition": "function", "class_specifier": "class", "struct_specifier": "struct", "enum_specifier": "enum", "namespace_definition": "namespace"},
    "Rust": {"function_item": "function", "struct_item": "struct", "enum_item": "enum", "trait_item": "trait", "impl_item": "impl", "mod_item": "module"},
    "JavaScript": {"function_declaration": "function", "generator_function_declaration": "function", "class_declaration": "class", "method_definition": "method"},
    "TypeScript": {"function_declaration": "function", "generator_function_declaration": "function", "class_declaration": "class", "abstract_class_declaration": "class", "method_definition": "method", "interface_declaration": "interface", "type_alias_declaration": "interface", "enum_declaration": "enum"},
    "Java": {"class_declaration": "class", "interface_declaration": "interface", "enum_declaration": "enum", "record_declaration": "class", "method_declaration": "method", "constructor_declaration": "method"},
    "Kotlin": {"class_declaration": "class", "object_declaration": "class", "function_declaration": "function", "type_alias": "interface"},
    "Go": {"function_declaration": "function", "method_declaration": "method", "type_spec": "struct"},
}

_IDENTIFIER_TYPES = {
    "identifier", "type_identifier", "field_identifier", "namespace_identifier",
    "scoped_identifier", "qualified_identifier", "name", "property_identifier",
    "private_property_identifier", "simple_identifier",
}
_CALL_TYPES = {"call_expression", "method_invocation"}
_IMPORT_TYPES = {
    "preproc_include", "use_declaration", "import_declaration", "import_statement",
    "import_header", "import_spec",
}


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


def _field_identifier(node, *fields: str) -> str | None:
    for field in fields:
        candidate = node.child_by_field_name(field)
        if candidate is not None:
            value = _first_identifier(candidate)
            if value:
                return value
    return None


def _declaration_kind(node, declarations: dict[str, str]) -> str | None:
    kind = declarations.get(node.type)
    if node.type == "type_spec":
        # Go's type_spec represents structs, interfaces, aliases, and named
        # primitive types. Only emit structural kinds we can identify safely.
        type_node = node.child_by_field_name("type")
        if type_node is None:
            return None
        if type_node.type == "struct_type":
            return "struct"
        if type_node.type == "interface_type":
            return "interface"
        return None
    return kind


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
    # Kotlin's tree-sitter grammar represents class/object names as a direct
    # simple_identifier child rather than consistently exposing a "name" field.
    # Restrict this fallback to type-like declarations to avoid picking up
    # identifiers from function bodies or expressions.
    if kind in {"class", "interface", "enum", "struct", "trait"}:
        for child in node.children:
            if child.type in _IDENTIFIER_TYPES:
                value = _text(child).strip()
                if value:
                    return value
    if kind == "function":
        declarator = node.child_by_field_name("declarator")
        return _first_identifier(declarator or node)
    return None


def _call_name(node) -> str | None:
    if node.type == "method_invocation":
        return _field_identifier(node, "name", "method")
    function_node = None
    for field in ("function", "callee", "calleeExpression"):
        function_node = node.child_by_field_name(field)
        if function_node is not None:
            break
    if function_node is not None:
        if function_node.type in {
            "member_expression", "optional_member_expression",
            "selector_expression", "navigation_expression",
        }:
            member = _field_identifier(function_node, "property", "field", "name", "suffix")
            if member:
                return member
        return _first_identifier(function_node)
    return _field_identifier(node, "field", "property", "name") or _first_identifier(node)


def _import_name(node) -> str | None:
    source = node.child_by_field_name("source") or node.child_by_field_name("path")
    if source is not None:
        return _text(source).strip().strip('"').strip("'") or None
    value = _text(node).strip()
    if node.type == "preproc_include":
        value = value.removeprefix("#include").strip()
        return value.strip('"<> ') or None
    if node.type in {"use_declaration"}:
        return value.removeprefix("use").rstrip(";").strip() or None
    if node.type in {"import_declaration", "import_statement", "import_header"}:
        return value.removeprefix("import").rstrip(";").strip().strip('"').strip("'") or None
    return value or None


def _inheritance_targets(node, language: str) -> list[str]:
    """Extract syntactic base/trait references for supported grammars.

    Avoid inferring inheritance from arbitrary type mentions. Languages
    without a supported inheritance construct return no targets.
    """
    targets: list[str] = []

    def add(value: str | None) -> None:
        if value and value not in targets:
            targets.append(value.split("<", 1)[0].strip())

    if language in {"C++", "C/C++", "CUDA"}:
        for branch in _walk(node):
            if branch.type == "base_class_clause":
                for child in branch.children:
                    if child.type in _IDENTIFIER_TYPES:
                        add(_text(child).strip())
                    elif child.type in {"type_identifier", "qualified_identifier", "template_type"}:
                        add(_first_identifier(child))
    elif language == "Java":
        for field in ("superclass", "interfaces", "extends_interfaces"):
            value = node.child_by_field_name(field)
            if value is None:
                continue
            if field == "superclass":
                add(_first_identifier(value))
            else:
                for branch in _walk(value):
                    if branch.type in {"type_identifier", "scoped_type_identifier"}:
                        add(_first_identifier(branch))
    elif language in {"JavaScript", "TypeScript"}:
        for branch in _walk(node):
            if branch.type == "class_heritage":
                # The JavaScript grammar represents "extends Base" directly
                # as class_heritage -> extends + identifier. TypeScript may
                # instead nest extends_clause/implements_clause nodes here.
                for child in branch.children:
                    if child.type in _IDENTIFIER_TYPES:
                        add(_text(child).strip())
            elif branch.type in {"extends_clause", "implements_clause", "extends_type_clause", "implements_type_clause"}:
                # Ignore type arguments; only direct clause references are used.
                for child in branch.children:
                    if child.type in _IDENTIFIER_TYPES:
                        add(_text(child).strip())
                    elif child.type in {"generic_type", "nested_type_identifier", "type_identifier"}:
                        add(_first_identifier(child))
    elif language == "Kotlin":
        for branch in _walk(node):
            if branch.type == "delegation_specifier":
                add(_first_identifier(branch))
    elif language == "Rust" and node.type == "impl_item":
        # For impl Trait for ConcreteType, the impl record points to Trait.
        add(_first_identifier(node.child_by_field_name("trait")))

    return [target for target in targets if target]


def _import_symbol_aliases(node, language: str) -> dict[str, str]:
    """Extract conservative named-import aliases for JavaScript and TypeScript."""
    if language not in {"JavaScript", "TypeScript"} or node.type not in {
        "import_statement", "import_declaration"
    }:
        return {}
    value = _text(node)
    match = re.search(r"\{([^{}]+)\}\s*from\s*['\"]", value)
    if not match:
        return {}
    aliases: dict[str, str] = {}
    for specifier in match.group(1).split(","):
        item = specifier.strip()
        if not item:
            continue
        item = re.sub(r"^type\s+", "", item)
        parts = re.split(r"\s+as\s+", item)
        exported = parts[0].strip()
        local = parts[-1].strip()
        if exported.isidentifier() and local.isidentifier():
            aliases[local] = exported
    return aliases


def parse_structural_source(
    *, path: str, language: str, source: str
) -> tuple[list[SymbolRecord], list[RelationshipRecord]] | None:
    """Parse one supported source file; None means use text-only indexing."""
    # TSX has a distinct Tree-sitter grammar from plain TypeScript. Select it
    # by extension so JSX syntax does not force otherwise-parseable files into
    # text-only fallback.
    grammar = (
        "tsx" if language == "TypeScript" and path.lower().endswith(".tsx")
        else GRAMMARS.get(language)
    )
    declarations = _DECLARATIONS.get(language)
    if grammar is None or declarations is None:
        return None

    try:
        from tree_sitter_language_pack import get_parser

        # tree-sitter-language-pack 1.28.x does not expose has_parser().
        # Tree-sitter's Parser.parse() expects UTF-8 bytes, not Python str.
        tree = get_parser(grammar).parse(source.encode("utf-8"))
    except Exception:
        # Optional native grammars must never abort repository ingestion.
        return None

    if tree is None:
        return None

    root = tree.root_node
    file_id = f"{path}::source"
    records = [SymbolRecord(
        id=file_id, kind="file", name=path.rsplit("/", 1)[-1],
        language=language, path=path, line_start=1,
        line_end=max(1, len(source.splitlines())),
        extraction_method="tree_sitter",
        confidence=0.8 if root.has_error else 1.0,
        metadata={"structural_parse": True, "syntax_errors": bool(root.has_error)},
    )]
    relationships: list[RelationshipRecord] = []

    def visit(node, parent_id: str, parent_kind: str | None = None) -> None:
        node_kind = _declaration_kind(node, declarations)
        current_parent, current_kind = parent_id, parent_kind
        if node_kind:
            name = _declaration_name(node, node_kind)
            if name:
                start, end = node.start_point.row + 1, node.end_point.row + 1
                kind = node_kind
                if kind == "function" and parent_kind in {"class", "struct", "trait", "impl"}:
                    kind = "method"
                symbol_id = f"{path}::{name}@L{start}"
                record = SymbolRecord(
                    id=symbol_id, kind=kind, name=name, language=language,
                    path=path, line_start=start, line_end=max(start, end),
                    extraction_method="tree_sitter_partial" if root.has_error else "tree_sitter",
                    confidence=0.75 if root.has_error else 0.95,
                    parent_id=parent_id, metadata={"syntax_node": node.type},
                )
                records.append(record)
                relationships.append(RelationshipRecord(
                    source_id=parent_id, target_id=symbol_id, kind="contains",
                    extraction_method="tree_sitter", confidence=record.confidence,
                ))
                if kind in {"class", "interface", "struct", "trait", "impl"}:
                    for base_name in _inheritance_targets(node, language):
                        relationships.append(RelationshipRecord(
                            source_id=symbol_id, target_name=base_name,
                            kind="inherits", extraction_method="tree_sitter",
                            confidence=0.75 if root.has_error else 0.9,
                            metadata={"syntax_node": node.type},
                        ))
                current_parent, current_kind = symbol_id, kind

                def collect_calls(branch) -> None:
                    if branch is not node and _declaration_kind(branch, declarations):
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

    import_nodes = (
        {"import_spec"} if language == "Go"
        else _IMPORT_TYPES
    )
    for node in _walk(root):
        if node.type in import_nodes:
            imported = _import_name(node)
            if imported:
                aliases = _import_symbol_aliases(node, language)
                relationships.append(RelationshipRecord(
                    source_id=file_id, target_name=imported, kind="imports",
                    extraction_method="tree_sitter",
                    confidence=0.75 if root.has_error else 0.9,
                    metadata={"symbol_aliases": aliases} if aliases else {},
                ))

    local_functions: dict[str, list[str]] = {}
    for symbol in records:
        if symbol.kind in {"function", "method"}:
            local_functions.setdefault(symbol.name, []).append(symbol.id)
    for relationship in relationships:
        if relationship.kind == "calls" and not relationship.target_id:
            candidates = local_functions.get(relationship.target_name or "", [])
            if len(candidates) == 1:
                relationship.target_id = candidates[0]

    return records, relationships
