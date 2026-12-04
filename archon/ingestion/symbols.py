"""Language-neutral intermediate representation for repository ingestion.

The existing Python AST models remain the source of truth. This module adapts
them into stable, language-neutral records that future language parsers can emit.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

SymbolKind = Literal["file", "class", "function", "method", "struct", "interface", "enum", "trait", "impl", "namespace", "module"]
RelationshipKind = Literal["contains", "calls", "imports", "inherits"]


class SymbolRecord(BaseModel):
    """A declaration or source file with stable provenance."""

    id: str
    kind: SymbolKind
    name: str
    language: str
    path: str
    line_start: int = 1
    line_end: int = 1
    extraction_method: str
    confidence: float = 1.0
    parent_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class RelationshipRecord(BaseModel):
    """A relationship/reference; unresolved targets are deliberately retained by name."""

    source_id: str
    kind: RelationshipKind
    target_id: str | None = None
    target_name: str | None = None
    extraction_method: str
    confidence: float = 1.0
    metadata: dict[str, Any] = Field(default_factory=dict)


class UnifiedParseResult(BaseModel):
    """Normalized output shared by all language-specific parser adapters."""

    symbols: list[SymbolRecord] = Field(default_factory=list)
    relationships: list[RelationshipRecord] = Field(default_factory=list)
    language_counts: dict[str, int] = Field(default_factory=dict)


def normalize_parse_result(parse_result) -> UnifiedParseResult:
    """Adapt the current Python AST + generic source inventory to neutral records.

    No unresolved call/import is converted into a graph edge. Its target name is
    retained so a later resolver can establish the relationship with evidence.
    """
    result = UnifiedParseResult(
        language_counts={"Python": len(parse_result.modules), **getattr(parse_result, "language_counts", {})}
    )

    module_ids = {module.id for module in parse_result.modules}
    class_ids: dict[tuple[str, str], str] = {}

    for module in parse_result.modules:
        result.symbols.append(SymbolRecord(
            id=module.id, kind="file", name=module.id.rsplit("/", 1)[-1],
            language="Python", path=module.id, line_start=1,
            line_end=max(1, module.line_count), extraction_method="python_ast",
            metadata={"absolute_path": module.path},
        ))

    for cls in parse_result.classes:
        class_ids[(cls.module_path, cls.name)] = cls.id
        result.symbols.append(SymbolRecord(
            id=cls.id, kind="class", name=cls.name, language="Python",
            path=cls.module_path, line_start=cls.line_start, line_end=cls.line_end,
            extraction_method="python_ast", parent_id=cls.module_path,
            metadata={"bases": cls.bases, "docstring": cls.docstring},
        ))
        result.relationships.append(RelationshipRecord(
            source_id=cls.module_path, target_id=cls.id, kind="contains",
            extraction_method="python_ast",
        ))
        for base in cls.bases:
            result.relationships.append(RelationshipRecord(
                source_id=cls.id, target_name=base, kind="inherits",
                extraction_method="python_ast", confidence=0.8,
            ))

    for fn in parse_result.functions:
        is_method = bool(fn.class_name)
        parent_id = class_ids.get((fn.module_path, fn.class_name)) if is_method else fn.module_path
        result.symbols.append(SymbolRecord(
            id=fn.id, kind="method" if is_method else "function",
            name=fn.name, language="Python", path=fn.module_path,
            line_start=fn.line_start, line_end=fn.line_end,
            extraction_method="python_ast", parent_id=parent_id or fn.module_path,
            metadata={
                "args": fn.args, "return_type": fn.return_type,
                "docstring": fn.docstring, "complexity": fn.complexity,
                "class_name": fn.class_name,
            },
        ))
        result.relationships.append(RelationshipRecord(
            source_id=parent_id or fn.module_path, target_id=fn.id,
            kind="contains", extraction_method="python_ast",
        ))
        for called in fn.calls:
            result.relationships.append(RelationshipRecord(
                source_id=fn.id, target_name=called, kind="calls",
                extraction_method="python_ast", confidence=0.8,
            ))

    for module in parse_result.modules:
        for imported in module.imports:
            result.relationships.append(RelationshipRecord(
                source_id=module.id, target_name=imported, kind="imports",
                extraction_method="python_ast", confidence=0.8,
            ))

    for source in getattr(parse_result, "source_files", []):
        path = source["path"]
        result.symbols.append(SymbolRecord(
            id=source["id"], kind="file", name=path.rsplit("/", 1)[-1],
            language=source["language"], path=path, line_start=1,
            line_end=max(1, source["line_count"]),
            extraction_method="text_index", confidence=1.0,
            metadata={"structural_parse": False},
        ))

    return result
