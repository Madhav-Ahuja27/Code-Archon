from pathlib import Path

from archon.ingestion.multi_language import parse_multilanguage_repository
from archon.retrieval.vector_store import ContextEngine


def test_mixed_repository_keeps_python_ast_and_indexes_other_languages(tmp_path: Path):
    (tmp_path / "main.py").write_text("def serve():\n    return 1\n", encoding="utf-8")
    (tmp_path / "kernel.cu").write_text(
        "__global__ void attention_kernel() {\n    // attention path\n}\n",
        encoding="utf-8",
    )
    (tmp_path / "router.rs").write_text(
        "pub fn route_request() {\n    select_worker();\n}\n",
        encoding="utf-8",
    )

    parsed = parse_multilanguage_repository(tmp_path)

    assert [fn.name for fn in parsed.functions] == ["serve"]
    assert parsed.language_counts == {"CUDA": 1, "Rust": 1}
    chunks = ContextEngine.chunks_from_parse_result(parsed)
    assert any(c.file_path == "kernel.cu" and "attention_kernel" in c.text for c in chunks)
    assert any(c.file_path == "router.rs" and c.line_start == 1 for c in chunks)


def test_skips_vendor_and_binary_files(tmp_path: Path):
    vendor = tmp_path / "vendor"
    vendor.mkdir()
    (vendor / "ignored.cpp").write_text("int ignored() {}", encoding="utf-8")
    (tmp_path / "image.cu").write_bytes(b"\x00\x01\x02")

    parsed = parse_multilanguage_repository(tmp_path)

    assert parsed.source_files == []
    assert parsed.language_counts == {}
