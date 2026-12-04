from pathlib import Path

from archon.ingestion.multi_language import parse_multilanguage_repository


def test_unified_model_normalizes_python_symbols_and_relationships(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("archon.ingestion.multi_language.parse_structural_source", lambda **kwargs: None)
    (tmp_path / "app.py").write_text(
        "class Service:\n"
        "    def run(self):\n"
        "        helper()\n"
        "\ndef helper():\n"
        "    return 1\n",
        encoding="utf-8",
    )
    (tmp_path / "kernel.cu").write_text(
        "__global__ void launch_kernel() {}\n", encoding="utf-8"
    )

    parsed = parse_multilanguage_repository(tmp_path)
    unified = parsed.unified

    kinds = {(symbol.name, symbol.kind, symbol.language) for symbol in unified.symbols}
    assert ("app.py", "file", "Python") in kinds
    assert ("Service", "class", "Python") in kinds
    assert ("run", "method", "Python") in kinds
    assert ("helper", "function", "Python") in kinds
    assert ("kernel.cu", "file", "CUDA") in kinds

    run_symbol = next(s for s in unified.symbols if s.name == "run")
    service_symbol = next(s for s in unified.symbols if s.name == "Service")
    assert run_symbol.parent_id == service_symbol.id
    assert run_symbol.extraction_method == "python_ast"

    call = next(r for r in unified.relationships
                if r.source_id == run_symbol.id and r.kind == "calls")
    assert call.target_name == "helper"
    assert call.target_id is None

    cuda_file = next(s for s in unified.symbols if s.name == "kernel.cu")
    assert cuda_file.metadata["structural_parse"] is False
    assert cuda_file.extraction_method == "text_index"


def test_unified_model_keeps_existing_parse_result_contract(tmp_path: Path):
    (tmp_path / "main.py").write_text("def main():\n    pass\n", encoding="utf-8")
    parsed = parse_multilanguage_repository(tmp_path)

    assert [fn.name for fn in parsed.functions] == ["main"]
    assert parsed.unified.language_counts["Python"] == 1
    assert parsed.unified.symbols
