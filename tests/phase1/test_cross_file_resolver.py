from archon.ingestion.cross_file_resolver import resolve_unified_relationships
from archon.ingestion.symbols import RelationshipRecord, SymbolRecord, UnifiedParseResult


def _file(path, language="JavaScript"):
    return SymbolRecord(
        id=f"{path}::source", kind="file", name=path.rsplit("/", 1)[-1],
        language=language, path=path, extraction_method="tree_sitter",
    )


def _function(path, name, language="JavaScript"):
    return SymbolRecord(
        id=f"{path}::{name}@L1", kind="function", name=name,
        language=language, path=path, line_start=1, line_end=2,
        extraction_method="tree_sitter", parent_id=f"{path}::source",
    )


def test_resolves_imported_symbol_call_across_files():
    caller = _file("src/main.js")
    dependency = _file("src/boot.js")
    start = _function("src/main.js", "start")
    boot = _function("src/boot.js", "boot")
    imported = RelationshipRecord(
        source_id=caller.id, kind="imports", target_name="./boot.js",
        extraction_method="tree_sitter",
    )
    call = RelationshipRecord(
        source_id=start.id, kind="calls", target_name="boot",
        extraction_method="tree_sitter",
    )
    parsed = UnifiedParseResult(
        symbols=[caller, dependency, start, boot],
        relationships=[imported, call],
    )

    counts = resolve_unified_relationships(parsed)

    assert imported.target_id == dependency.id
    assert call.target_id == boot.id
    assert call.metadata["resolution"] == "unique_import_scope"
    assert counts["imports"] == 1
    assert counts["calls"] == 1


def test_does_not_resolve_ambiguous_imported_call():
    caller = _file("src/main.js")
    first = _file("src/one.js")
    second = _file("src/two.js")
    start = _function("src/main.js", "start")
    boot_one = _function("src/one.js", "boot")
    boot_two = _function("src/two.js", "boot")
    parsed = UnifiedParseResult(
        symbols=[caller, first, second, start, boot_one, boot_two],
        relationships=[
            RelationshipRecord(
                source_id=caller.id, kind="imports", target_name="./one.js",
                extraction_method="tree_sitter",
            ),
            RelationshipRecord(
                source_id=caller.id, kind="imports", target_name="./two.js",
                extraction_method="tree_sitter",
            ),
            RelationshipRecord(
                source_id=start.id, kind="calls", target_name="boot",
                extraction_method="tree_sitter",
            ),
        ],
    )

    counts = resolve_unified_relationships(parsed)

    call = next(r for r in parsed.relationships if r.kind == "calls")
    assert call.target_id is None
    assert counts["ambiguous"] == 1


def test_does_not_resolve_unimported_non_go_symbol():
    caller = _file("src/main.js")
    dependency = _file("src/boot.js")
    start = _function("src/main.js", "start")
    boot = _function("src/boot.js", "boot")
    call = RelationshipRecord(
        source_id=start.id, kind="calls", target_name="boot",
        extraction_method="tree_sitter",
    )
    parsed = UnifiedParseResult(
        symbols=[caller, dependency, start, boot], relationships=[call]
    )

    resolve_unified_relationships(parsed)

    assert call.target_id is None


def test_resolves_go_sibling_package_call_without_import():
    caller = _file("pkg/main.go", "Go")
    dependency = _file("pkg/boot.go", "Go")
    start = _function("pkg/main.go", "start", "Go")
    boot = _function("pkg/boot.go", "boot", "Go")
    call = RelationshipRecord(
        source_id=start.id, kind="calls", target_name="boot",
        extraction_method="tree_sitter",
    )
    parsed = UnifiedParseResult(
        symbols=[caller, dependency, start, boot], relationships=[call]
    )

    resolve_unified_relationships(parsed)

    assert call.target_id == boot.id



def test_resolves_inheritance_from_an_imported_file():
    from archon.ingestion.symbols import SymbolRecord

    child_file = _file("src/child.js")
    base_file = _file("src/base.js")
    child = SymbolRecord(
        id="src/child.js::Child@L1", kind="class", name="Child",
        language="JavaScript", path="src/child.js", line_start=1, line_end=3,
        extraction_method="tree_sitter", parent_id=child_file.id,
    )
    base = SymbolRecord(
        id="src/base.js::Base@L1", kind="class", name="Base",
        language="JavaScript", path="src/base.js", line_start=1, line_end=2,
        extraction_method="tree_sitter", parent_id=base_file.id,
    )
    imported = RelationshipRecord(
        source_id=child_file.id, kind="imports", target_name="./base.js",
        extraction_method="tree_sitter",
    )
    inherits = RelationshipRecord(
        source_id=child.id, kind="inherits", target_name="Base",
        extraction_method="tree_sitter",
    )
    parsed = UnifiedParseResult(
        symbols=[child_file, base_file, child, base],
        relationships=[imported, inherits],
    )

    counts = resolve_unified_relationships(parsed)

    assert imported.target_id == base_file.id
    assert inherits.target_id == base.id
    assert inherits.metadata["resolution"] == "unique_import_scope"
    assert counts["inherits"] == 1


def test_resolves_javascript_named_import_alias():
    caller = _file("src/main.js")
    dependency = _file("src/boot.js")
    start = _function("src/main.js", "start")
    boot = _function("src/boot.js", "boot")
    imported = RelationshipRecord(
        source_id=caller.id, kind="imports", target_name="./boot.js",
        extraction_method="tree_sitter",
        metadata={"symbol_aliases": {"startBoot": "boot"}},
    )
    call = RelationshipRecord(
        source_id=start.id, kind="calls", target_name="startBoot",
        extraction_method="tree_sitter",
    )
    parsed = UnifiedParseResult(
        symbols=[caller, dependency, start, boot],
        relationships=[imported, call],
    )

    counts = resolve_unified_relationships(parsed)

    assert imported.target_id == dependency.id
    assert call.target_id == boot.id
    assert call.metadata["resolution"] == "unique_import_scope"
    assert counts["calls"] == 1


def test_does_not_apply_import_alias_to_unrelated_file():
    caller = _file("src/main.js")
    first = _file("src/one.js")
    second = _file("src/two.js")
    start = _function("src/main.js", "start")
    boot = _function("src/one.js", "boot")
    imported = RelationshipRecord(
        source_id=caller.id, kind="imports", target_name="./one.js",
        extraction_method="tree_sitter",
        metadata={"symbol_aliases": {"startBoot": "boot"}},
    )
    unrelated_import = RelationshipRecord(
        source_id=caller.id, kind="imports", target_name="./two.js",
        extraction_method="tree_sitter",
    )
    other_boot = _function("src/two.js", "startBoot")
    call = RelationshipRecord(
        source_id=start.id, kind="calls", target_name="startBoot",
        extraction_method="tree_sitter",
    )
    parsed = UnifiedParseResult(
        symbols=[caller, first, second, start, boot, other_boot],
        relationships=[imported, unrelated_import, call],
    )

    resolve_unified_relationships(parsed)

    assert call.target_id is None
