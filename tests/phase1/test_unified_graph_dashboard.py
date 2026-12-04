from pathlib import Path

from archon.graph.builder import build_graph
from archon.graph.neo4j_client import make_graph_store
from archon.ingestion.multi_language import parse_multilanguage_repository
from archon.ui_export import build_ui


def _mixed_repo(root: Path):
    (root / "app.py").write_text(
        "class Service:\n"
        "    def run(self):\n"
        "        helper()\n"
        "\ndef helper():\n"
        "    return 1\n",
        encoding="utf-8",
    )
    (root / "kernel.cu").write_text(
        "__global__ void attention_kernel() {\n"
        "    // attention implementation\n"
        "}\n",
        encoding="utf-8",
    )
    (root / "router.rs").write_text(
        "pub fn route_request() {\n"
        "    select_worker();\n"
        "}\n",
        encoding="utf-8",
    )


def test_graph_contains_non_python_source_files_and_preserves_python_graph(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("archon.ingestion.multi_language.parse_structural_source", lambda **kwargs: None)
    _mixed_repo(tmp_path)
    parsed = parse_multilanguage_repository(tmp_path)
    store = make_graph_store(force_inmemory=True)

    counts = build_graph(parsed, store)
    nodes = {node.id: node for node in store.all_nodes()}
    edges = store.all_edges()

    assert nodes["kernel.cu"].label == "SourceFile"
    assert nodes["kernel.cu"].properties["language"] == "CUDA"
    assert nodes["kernel.cu"].properties["extraction_method"] == "text_index"
    assert nodes["router.rs"].label == "SourceFile"
    assert nodes["app.py"].label == "Module"
    assert nodes["app.py::Service"].label == "Class"
    assert nodes["app.py::helper"].label == "Function"
    assert any(edge.rel_type == "CALLS"
               and edge.source_id.endswith("::run")
               and edge.target_id.endswith("::helper")
               for edge in edges)
    assert counts["source_files"] == 2


def test_dashboard_exports_all_language_symbols_and_source_windows(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("archon.ingestion.multi_language.parse_structural_source", lambda **kwargs: None)
    _mixed_repo(tmp_path)
    parsed = parse_multilanguage_repository(tmp_path)
    store = make_graph_store(force_inmemory=True)
    build_graph(parsed, store)

    output = tmp_path.parent / (tmp_path.name + "-dashboard")
    dashboard = build_ui(
        store=store,
        parse_result=parsed,
        final={"tasks": [], "unknowns": [], "rejected": [], "complete": False,
               "iteration": 0, "findings": [], "evidence": []},
        repo=tmp_path,
        goal="Inspect mixed-language source",
        session="test-session",
        mode="heuristic",
        out_path=output / "index.html",
    )

    html = dashboard.read_text(encoding="utf-8")
    assert "All-language symbols" in html
    assert '"language": "CUDA"' in html
    assert '"language": "Rust"' in html
    assert "kernel.cu" in html
    assert "router.rs" in html



def test_real_mixed_language_pipeline_reaches_retrieval_graph_and_dashboard(tmp_path: Path):
    """Exercise real TSX/Go grammars through the user-visible mixed-repo pipeline."""
    from archon.retrieval.bm25 import BM25Index
    from archon.retrieval.vector_store import ContextEngine, VectorStore

    (tmp_path / "app.py").write_text(
        "def start():\\n    return 'ready'\\n", encoding="utf-8"
    )
    (tmp_path / "App.tsx").write_text(
        'import { routeRequest } from "./router";\\n'
        "export function App() {\\n"
        "  return <button onClick={() => routeRequest()}>Run</button>;\\n"
        "}\\n",
        encoding="utf-8",
    )
    (tmp_path / "router.go").write_text(
        "package router\\n"
        "func selectWorker() {}\\n"
        "func routeRequest() { selectWorker() }\\n",
        encoding="utf-8",
    )

    parsed = parse_multilanguage_repository(tmp_path)
    assert [fn.name for fn in parsed.functions] == ["start"]
    assert parsed.language_counts == {"Go": 1, "TypeScript": 1}

    tsx_symbols = [
        symbol for symbol in parsed.unified.symbols
        if symbol.path == "App.tsx" and symbol.name == "App"
    ]
    go_symbols = [
        symbol for symbol in parsed.unified.symbols
        if symbol.path == "router.go" and symbol.name in {"routeRequest", "selectWorker"}
    ]
    assert tsx_symbols and tsx_symbols[0].extraction_method.startswith("tree_sitter")
    assert {symbol.name for symbol in go_symbols} == {"routeRequest", "selectWorker"}
    assert all(symbol.extraction_method.startswith("tree_sitter") for symbol in go_symbols)

    chunks = ContextEngine.chunks_from_parse_result(parsed)
    bm25 = BM25Index()
    bm25.build(chunks)
    vector_store = VectorStore(use_hash_embed=True)
    vector_store.add_chunks(chunks)
    engine = ContextEngine(bm25, vector_store)
    retrieved = engine.query("route request select worker", top_k=10)
    assert any("router.go" == item.file_path for item in retrieved)
    assert any("App.tsx" == item.file_path for item in retrieved)

    store = make_graph_store(force_inmemory=True)
    build_graph(parsed, store)
    nodes = {node.id: node for node in store.all_nodes()}
    assert nodes["app.py"].label == "Module"
    assert any(
        node.label == "Symbol" and node.properties.get("name") == "App"
        for node in nodes.values()
    )
    assert any(
        edge.rel_type == "CALLS"
        and edge.source_id.startswith("router.go::routeRequest@")
        and edge.target_id.startswith("router.go::selectWorker@")
        for edge in store.all_edges()
    )

    output = tmp_path.parent / (tmp_path.name + "-mixed-e2e")
    dashboard = build_ui(
        store=store,
        parse_result=parsed,
        final={"tasks": [], "unknowns": [], "rejected": [], "complete": False,
               "iteration": 0, "findings": [], "evidence": []},
        repo=tmp_path,
        goal="Trace the frontend request into the Go router",
        session="mixed-language-e2e",
        mode="heuristic",
        out_path=output / "index.html",
    )
    html = dashboard.read_text(encoding="utf-8")
    assert "App.tsx" in html
    assert "router.go" in html
    assert '"language": "TypeScript"' in html
    assert '"language": "Go"' in html
