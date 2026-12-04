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
    class_name = FakeNode("identifier", "Engine")
    class_body = FakeNode("class_body", children=[method])
    cls = FakeNode(
        "class_declaration", "class Engine { run() {} }",
        children=[class_name, class_body], fields={"name": class_name},
        start=2, end=6,
    )
    root = FakeNode("program", children=[import_node, cls], start=0, end=7)
    tree = SimpleNamespace(root_node=root)
    fake_pack = ModuleType("tree_sitter_language_pack")
    fake_pack.has_parser = lambda language: language == "javascript"
    fake_pack.get_parser = lambda language: SimpleNamespace(parse=lambda source: tree)
    monkeypatch.setitem(sys.modules, "tree_sitter_language_pack", fake_pack)

    parsed = parse_structural_source(
        path="src/engine.js", language="JavaScript",
        source='import { boot } from "./engine.js";\\nclass Engine { run() { engine.boot(); } }',
    )

    assert parsed is not None
    symbols, relationships = parsed
    by_name = {symbol.name: symbol for symbol in symbols}
    assert by_name["Engine"].kind == "class"
    assert by_name["run"].kind == "method"
    assert by_name["run"].parent_id == by_name["Engine"].id
    assert any(r.kind == "calls" and r.target_name == "boot" for r in relationships)
    assert any(r.kind == "imports" and r.target_name == "./engine.js" for r in relationships)
