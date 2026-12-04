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
