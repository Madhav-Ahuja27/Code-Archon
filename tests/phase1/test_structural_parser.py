import sys
from types import ModuleType, SimpleNamespace

from archon.ingestion.structural_parser import parse_structural_source


class FakeNode:
    def __init__(self, kind, text="", children=(), fields=None, start=0, end=0):
        self.type = kind
        self.text = text.encode("utf-8")
        self.children = list(children)
        self.fields = fields or {}
        self.start_point = SimpleNamespace(row=start)
        self.end_point = SimpleNamespace(row=end)
        self.has_error = False

    def child_by_field_name(self, name):
        return self.fields.get(name)


def test_cpp_extraction_emits_nested_symbols_calls_and_imports(monkeypatch):
    include = FakeNode("preproc_include", '#include "engine.hpp"')
    method_name = FakeNode("identifier", "run")
    declarator = FakeNode("function_declarator", children=[method_name])
    call_target = FakeNode("identifier", "boot_engine")
    call = FakeNode(
        "call_expression", "boot_engine()",
        children=[call_target], fields={"function": call_target},
    )
    body = FakeNode("compound_statement", children=[call])
    method = FakeNode(
        "function_definition", children=[declarator, body],
        fields={"declarator": declarator}, start=4, end=8,
    )
    class_name = FakeNode("type_identifier", "Engine")
    class_body = FakeNode("field_declaration_list", children=[method])
    cls = FakeNode(
        "class_specifier", children=[class_name, class_body],
        fields={"name": class_name}, start=3, end=9,
    )
    namespace_name = FakeNode("identifier", "runtime")
    namespace = FakeNode(
        "namespace_definition", children=[namespace_name, cls],
        fields={"name": namespace_name}, start=2, end=10,
    )
    root = FakeNode("translation_unit", children=[include, namespace], start=0, end=10)
    tree = SimpleNamespace(root_node=root)
    fake_pack = ModuleType("tree_sitter_language_pack")
    fake_pack.has_parser = lambda language: language == "cpp"
    fake_pack.get_parser = lambda language: SimpleNamespace(parse=lambda source: tree)
    monkeypatch.setitem(sys.modules, "tree_sitter_language_pack", fake_pack)

    parsed = parse_structural_source(
        path="src/engine.cpp", language="C++",
        source='#include "engine.hpp"\nnamespace runtime { class Engine {}; }',
    )

    assert parsed is not None
    symbols, relationships = parsed
    by_name = {symbol.name: symbol for symbol in symbols}
    assert by_name["runtime"].kind == "namespace"
    assert by_name["Engine"].kind == "class"
    assert by_name["run"].kind == "method"
    assert by_name["run"].parent_id == by_name["Engine"].id
    assert any(r.kind == "calls" and r.target_name == "boot_engine" for r in relationships)
    assert any(r.kind == "imports" and "engine.hpp" in (r.target_name or "") for r in relationships)
    assert all(symbol.extraction_method == "tree_sitter" for symbol in symbols)


def test_javascript_extraction_emits_classes_methods_calls_and_imports(monkeypatch):
    imported_source = FakeNode("string", '"./engine.js"')
    import_node = FakeNode(
        "import_statement", 'import { boot } from "./engine.js"',
        fields={"source": imported_source},
    )
    method_name = FakeNode("property_identifier", "run")
    callee_object = FakeNode("identifier", "engine")
    callee_property = FakeNode("property_identifier", "boot")
    member = FakeNode(
        "member_expression", "engine.boot",
        children=[callee_object, callee_property],
        fields={"property": callee_property},
    )
    call = FakeNode(
        "call_expression", "engine.boot()",
        children=[member], fields={"function": member},
    )
    body = FakeNode("statement_block", children=[call])
    method = FakeNode(
        "method_definition", "run() { engine.boot(); }",
        children=[method_name, body], fields={"name": method_name, "body": body},
        start=3, end=5,
    )
    base_name = FakeNode("identifier", "Base")
    base_class = FakeNode(
        "class_declaration", "class Base {}",
        children=[FakeNode("class", "class"), base_name, FakeNode("class_body", "{}")],
        fields={"name": base_name}, start=1, end=1,
    )
    class_name = FakeNode("identifier", "Engine")
    heritage = FakeNode(
        "class_heritage", "extends Base",
        children=[FakeNode("extends", "extends"), FakeNode("identifier", "Base")],
    )
    class_body = FakeNode("class_body", children=[method])
    cls = FakeNode(
        "class_declaration", "class Engine extends Base { run() {} }",
        children=[class_name, heritage, class_body], fields={"name": class_name},
        start=2, end=6,
    )
    root = FakeNode("program", children=[import_node, base_class, cls], start=0, end=7)
    tree = SimpleNamespace(root_node=root)
    fake_pack = ModuleType("tree_sitter_language_pack")
    fake_pack.has_parser = lambda language: language == "javascript"
    fake_pack.get_parser = lambda language: SimpleNamespace(parse=lambda source: tree)
    monkeypatch.setitem(sys.modules, "tree_sitter_language_pack", fake_pack)

    parsed = parse_structural_source(
        path="src/engine.js", language="JavaScript",
        source='import { boot } from "./engine.js";\nclass Engine { run() { engine.boot(); } }',
    )

    assert parsed is not None
    symbols, relationships = parsed
    by_name = {symbol.name: symbol for symbol in symbols}
    assert by_name["Base"].kind == "class"
    assert by_name["Engine"].kind == "class"
    assert any(r.kind == "inherits" and r.source_id == by_name["Engine"].id
               and r.target_name == "Base" for r in relationships)
    assert by_name["run"].kind == "method"
    assert by_name["run"].parent_id == by_name["Engine"].id
    assert any(r.kind == "calls" and r.target_name == "boot" for r in relationships)
    assert any(r.kind == "imports" and r.target_name == "./engine.js" for r in relationships)

def _install_fake_parser(monkeypatch, grammar, root):
    tree = SimpleNamespace(root_node=root)
    fake_pack = ModuleType("tree_sitter_language_pack")
    fake_pack.has_parser = lambda language: language == grammar
    fake_pack.get_parser = lambda language: SimpleNamespace(parse=lambda source: tree)
    monkeypatch.setitem(sys.modules, "tree_sitter_language_pack", fake_pack)


def test_java_extraction_emits_types_methods_calls_and_imports(monkeypatch):
    imported = FakeNode("import_declaration", "import java.util.List;")
    call_name = FakeNode("identifier", "start")
    invocation = FakeNode(
        "method_invocation", "engine.start()",
        fields={"name": call_name},
    )
    body = FakeNode("block", children=[invocation])
    method_name = FakeNode("identifier", "launch")
    method = FakeNode(
        "method_declaration", children=[body],
        fields={"name": method_name, "body": body}, start=3, end=5,
    )
    class_name = FakeNode("identifier", "Engine")
    cls = FakeNode(
        "class_declaration", children=[class_name, method],
        fields={"name": class_name}, start=2, end=6,
    )
    root = FakeNode("program", children=[imported, cls], start=0, end=7)
    _install_fake_parser(monkeypatch, "java", root)

    parsed = parse_structural_source(
        path="src/Engine.java", language="Java",
        source="import java.util.List;\nclass Engine { void launch() {} }",
    )

    assert parsed is not None
    symbols, relationships = parsed
    by_name = {symbol.name: symbol for symbol in symbols}
    assert by_name["Engine"].kind == "class"
    assert by_name["launch"].kind == "method"
    assert by_name["launch"].parent_id == by_name["Engine"].id
    assert any(r.kind == "calls" and r.target_name == "start" for r in relationships)
    assert any(r.kind == "imports" and r.target_name == "java.util.List" for r in relationships)


def test_kotlin_extraction_emits_classes_functions_calls_and_imports(monkeypatch):
    imported = FakeNode("import_header", "import kotlin.collections.List")
    call_target = FakeNode("simple_identifier", "start")
    call = FakeNode("call_expression", "start()", fields={"calleeExpression": call_target})
    body = FakeNode("function_body", children=[call])
    function_name = FakeNode("simple_identifier", "launch")
    function = FakeNode(
        "function_declaration", children=[function_name, body],
        fields={"name": function_name, "body": body}, start=3, end=5,
    )
    class_name = FakeNode("simple_identifier", "Engine")
    cls = FakeNode(
        "class_declaration", children=[class_name, function],
        fields={"name": class_name}, start=2, end=6,
    )
    root = FakeNode("kotlin_file", children=[imported, cls], start=0, end=7)
    _install_fake_parser(monkeypatch, "kotlin", root)

    parsed = parse_structural_source(
        path="src/Engine.kt", language="Kotlin",
        source="import kotlin.collections.List\nclass Engine { fun launch() {} }",
    )

    assert parsed is not None
    symbols, relationships = parsed
    by_name = {symbol.name: symbol for symbol in symbols}
    assert by_name["Engine"].kind == "class"
    assert by_name["launch"].kind == "method"
    assert by_name["launch"].parent_id == by_name["Engine"].id
    assert any(r.kind == "calls" and r.target_name == "start" for r in relationships)
    assert any(r.kind == "imports" and r.target_name == "kotlin.collections.List" for r in relationships)


def test_go_extraction_emits_structs_methods_calls_and_imports(monkeypatch):
    import_path = FakeNode("interpreted_string_literal", '"fmt"')
    imported = FakeNode("import_spec", fields={"path": import_path})
    type_name = FakeNode("type_identifier", "Engine")
    struct_type = FakeNode("struct_type")
    type_spec = FakeNode(
        "type_spec", children=[type_name, struct_type],
        fields={"name": type_name, "type": struct_type}, start=2, end=4,
    )
    alias_name = FakeNode("type_identifier", "EngineID")
    alias_type = FakeNode("type_identifier", "string")
    alias_spec = FakeNode(
        "type_spec", children=[alias_name, alias_type],
        fields={"name": alias_name, "type": alias_type}, start=4, end=5,
    )
    method_name = FakeNode("field_identifier", "Start")
    selector_field = FakeNode("field_identifier", "Println")
    receiver = FakeNode("identifier", "fmt")
    selector = FakeNode(
        "selector_expression", "fmt.Println",
        children=[receiver, selector_field], fields={"field": selector_field},
    )
    call = FakeNode("call_expression", "fmt.Println()", children=[selector], fields={"function": selector})
    body = FakeNode("block", children=[call])
    method = FakeNode(
        "method_declaration", children=[body],
        fields={"name": method_name, "body": body}, start=5, end=7,
    )
    root = FakeNode("source_file", children=[imported, type_spec, alias_spec, method], start=0, end=8)
    _install_fake_parser(monkeypatch, "go", root)

    parsed = parse_structural_source(
        path="engine.go", language="Go",
        source='import "fmt"\ntype Engine struct {}\nfunc (e Engine) Start() {}',
    )

    assert parsed is not None
    symbols, relationships = parsed
    by_name = {symbol.name: symbol for symbol in symbols}
    assert by_name["Engine"].kind == "struct"
    assert "EngineID" not in by_name
    assert by_name["Start"].kind == "method"
    assert any(r.kind == "calls" and r.target_name == "Println" for r in relationships)
    assert any(r.kind == "imports" and r.target_name == "fmt" for r in relationships)




import pytest


@pytest.mark.parametrize(
    "language,grammar,path,source,expected_names,expected_bases",
    [
        (
            "C++", "cpp", "engine.cpp",
            '#include "engine.hpp"\nclass Base {};\nclass Engine : public Base { public: void run() { boot(); } };',
            {"Base", "Engine", "run"}, {"Base"},
        ),
        (
            "JavaScript", "javascript", "engine.js",
            'import { boot } from "./boot.js";\nclass Base {}\nclass Engine extends Base { run() { boot(); } }\nfunction start() {}',
            {"Base", "Engine", "run", "start"}, {"Base"},
        ),
        (
            "Java", "java", "Engine.java",
            'import java.util.List;\nclass Base {}\nclass Engine extends Base implements Runnable { void run() { start(); } }',
            {"Base", "Engine", "run"}, {"Base", "Runnable"},
        ),
        (
            "Kotlin", "kotlin", "Engine.kt",
            'import kotlin.collections.List\nopen class Base\nclass Engine : Base() { fun run() { start() } }',
            {"Base", "Engine", "run"}, {"Base"},
        ),
        (
            "Go", "go", "engine.go",
            'package engine\nimport "fmt"\ntype Engine struct {}\nfunc (e Engine) Run() { fmt.Println("ok") }',
            {"Engine", "Run"}, set(),
        ),
    ],
)
def test_real_tree_sitter_grammar_extracts_representative_symbols(
    language, grammar, path, source, expected_names, expected_bases
):
    """Exercise a real grammar when its optional local cache is available."""
    try:
        from tree_sitter_language_pack import get_parser
    except ImportError:
        pytest.skip("optional tree-sitter-language-pack is not installed")

    # get_parser is the authoritative availability check for this package
    # version; initialize and parse directly so grammar errors are visible.
    # Parse once directly so grammar initialization/runtime errors are visible
    # instead of being silently converted into text-index fallback.
    get_parser(grammar).parse(source.encode("utf-8"))
    parsed = parse_structural_source(path=path, language=language, source=source)
    assert parsed is not None, f"{language} unexpectedly fell back to text indexing"
    symbols, relationships = parsed
    actual_names = {symbol.name for symbol in symbols}
    assert expected_names <= actual_names, (
        f"{language}: expected {sorted(expected_names)}, got {sorted(actual_names)}"
    )
    actual_bases = {
        relationship.target_name for relationship in relationships
        if relationship.kind == "inherits"
    }
    assert expected_bases <= actual_bases, (
        f"{language}: expected inheritance targets {sorted(expected_bases)}, "
        f"got {sorted(actual_bases)}"
    )


def test_cpp_class_extraction_emits_inherits_relationship(monkeypatch):
    base = FakeNode("type_identifier", "Base")
    clause = FakeNode("base_class_clause", children=[
        FakeNode("access_specifier", "public"), base,
    ])
    name = FakeNode("type_identifier", "Child")
    cls = FakeNode(
        "class_specifier", children=[name, clause],
        fields={"name": name}, start=1, end=4,
    )
    _install_fake_parser(monkeypatch, "cpp", FakeNode("translation_unit", children=[cls]))
    parsed = parse_structural_source(path="child.cpp", language="C++", source="class Child : public Base {}")
    assert parsed is not None
    symbols, relationships = parsed
    child = next(symbol for symbol in symbols if symbol.name == "Child")
    assert any(r.kind == "inherits" and r.source_id == child.id and r.target_name == "Base"
               for r in relationships)


def test_java_class_extraction_emits_extends_and_implements(monkeypatch):
    superclass = FakeNode("superclass", children=[FakeNode("type_identifier", "Base")])
    interfaces = FakeNode("super_interfaces", children=[
        FakeNode("type_list", children=[FakeNode("type_identifier", "Runnable")])
    ])
    name = FakeNode("identifier", "Child")
    cls = FakeNode(
        "class_declaration", children=[name, superclass, interfaces],
        fields={"name": name, "superclass": superclass, "interfaces": interfaces},
        start=1, end=5,
    )
    _install_fake_parser(monkeypatch, "java", FakeNode("program", children=[cls]))
    parsed = parse_structural_source(path="Child.java", language="Java", source="class Child extends Base implements Runnable {}")
    assert parsed is not None
    symbols, relationships = parsed
    child = next(symbol for symbol in symbols if symbol.name == "Child")
    targets = {r.target_name for r in relationships if r.kind == "inherits" and r.source_id == child.id}
    assert targets == {"Base", "Runnable"}


def test_typescript_class_extraction_emits_extends_and_implements(monkeypatch):
    heritage = FakeNode("class_heritage", children=[
        FakeNode("extends_clause", children=[FakeNode("identifier", "Base")]),
        FakeNode("implements_clause", children=[FakeNode("type_identifier", "Runnable")]),
    ])
    name = FakeNode("type_identifier", "Child")
    cls = FakeNode("class_declaration", children=[name, heritage],
                   fields={"name": name}, start=1, end=5)
    _install_fake_parser(monkeypatch, "typescript", FakeNode("program", children=[cls]))
    parsed = parse_structural_source(path="child.ts", language="TypeScript", source="class Child extends Base implements Runnable {}")
    assert parsed is not None
    symbols, relationships = parsed
    child = next(symbol for symbol in symbols if symbol.name == "Child")
    targets = {r.target_name for r in relationships if r.kind == "inherits" and r.source_id == child.id}
    assert targets == {"Base", "Runnable"}


def test_kotlin_class_extraction_emits_delegation_relationship(monkeypatch):
    delegation = FakeNode("delegation_specifier", children=[
        FakeNode("user_type", children=[FakeNode("type_identifier", "Base")])
    ])
    delegations = FakeNode("delegation_specifiers", children=[delegation])
    name = FakeNode("simple_identifier", "Child")
    cls = FakeNode("class_declaration", children=[name, delegations],
                   fields={"name": name}, start=1, end=4)
    _install_fake_parser(monkeypatch, "kotlin", FakeNode("kotlin_file", children=[cls]))
    parsed = parse_structural_source(path="Child.kt", language="Kotlin", source="class Child : Base()")
    assert parsed is not None
    symbols, relationships = parsed
    child = next(symbol for symbol in symbols if symbol.name == "Child")
    assert any(r.kind == "inherits" and r.source_id == child.id and r.target_name == "Base"
               for r in relationships)


def test_rust_trait_impl_emits_inherits_relationship(monkeypatch):
    concrete = FakeNode("type_identifier", "Concrete")
    trait = FakeNode("type_identifier", "Displayable")
    impl = FakeNode(
        "impl_item", children=[trait, concrete],
        fields={"trait": trait, "type": concrete}, start=1, end=4,
    )
    _install_fake_parser(monkeypatch, "rust", FakeNode("source_file", children=[impl]))
    parsed = parse_structural_source(path="impl.rs", language="Rust", source="impl Displayable for Concrete {}")
    assert parsed is not None
    symbols, relationships = parsed
    implementation = next(symbol for symbol in symbols if symbol.kind == "impl")
    assert any(r.kind == "inherits" and r.source_id == implementation.id
               and r.target_name == "Displayable" for r in relationships)

def test_javascript_named_import_aliases_are_preserved(monkeypatch):
    imported_source = FakeNode("string", '"./boot.js"')
    import_node = FakeNode(
        "import_statement",
        'import { boot as startBoot, shutdown } from "./boot.js"',
        fields={"source": imported_source},
    )
    _install_fake_parser(monkeypatch, "javascript", FakeNode("program", children=[import_node]))

    parsed = parse_structural_source(
        path="src/main.js", language="JavaScript",
        source='import { boot as startBoot, shutdown } from "./boot.js";',
    )

    assert parsed is not None
    _, relationships = parsed
    relation = next(item for item in relationships if item.kind == "imports")
    assert relation.target_name == "./boot.js"
    assert relation.metadata["symbol_aliases"] == {
        "startBoot": "boot",
        "shutdown": "shutdown",
    }


def test_real_tsx_grammar_extracts_components_from_jsx_source():
    """TSX files must use the TSX grammar rather than plain TypeScript."""
    try:
        from tree_sitter_language_pack import get_parser
    except ImportError:
        pytest.skip("optional tree-sitter-language-pack is not installed")

    source = (
        'import React from "react";\n'
        'export function App() {\n'
        '  return <main><span>Hello</span></main>;\n'
        '}\n'
    )
    get_parser("tsx").parse(source.encode("utf-8"))
    parsed = parse_structural_source(
        path="src/App.tsx", language="TypeScript", source=source
    )

    assert parsed is not None, "TSX unexpectedly fell back to text indexing"
    symbols, _ = parsed
    assert any(symbol.name == "App" and symbol.kind == "function" for symbol in symbols)
