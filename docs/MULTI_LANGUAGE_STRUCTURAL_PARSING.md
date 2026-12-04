# Multi-language structural parsing

## Scope of this milestone

Python continues to use the existing `ast_parser.py` pipeline unchanged.

The current Tree-sitter adapters add structural extraction for:

- C
- C++
- CUDA
- Rust
- JavaScript
- TypeScript
- Java
- Kotlin
- Go

For these languages, the normalized symbol model can contain file, function,
method, class, struct, enum, trait, impl, namespace, and module records where
the grammar exposes those declarations. It also extracts include/use/import statements
and function-call references. A call is linked to a graph node only when a
same-file declaration name is unambiguous; unresolved references remain in the
IR rather than being guessed into graph edges.

Other non-Python languages continue to receive the existing line-ranged text
indexing until their structural adapters are implemented. This is intentional:
a text-indexed file must not be represented as though it had AST-level
understanding.

## Optional dependency

Tree-sitter support is optional so the base Code-Archon install and the Python
pipeline do not depend on native grammar packages.

Install the extra in the project environment:

```powershell
python -m pip install -e ".[structural]"
```

## Prepare grammars

The ingestion path checks whether a grammar is already available locally. It
does not download grammars or make network requests while scanning a
repository. On a machine allowed to reach the grammar distribution service,
pre-download the first language set:

```powershell
python -c "from tree_sitter_language_pack import download; print(download(['c', 'cpp', 'cuda', 'rust', 'javascript', 'typescript', 'java', 'kotlin', 'go']))"
```

To inspect the local parser cache:

```powershell
python -c "from tree_sitter_language_pack import cache_dir; print(cache_dir())"
```

For an offline machine, transfer the package wheel(s) and the compatible
Tree-sitter grammar cache from a machine with the same operating system and
architecture. Keep the cache at the resolved location reported by
`cache_dir()`. If the package or grammar is unavailable, ingestion safely
falls back to text indexing for that file.

## Provenance and confidence

- Python symbols retain `extraction_method=python_ast`.
- Non-Python syntax-derived symbols use `tree_sitter`; files with syntax errors
  are marked `tree_sitter_partial` with reduced confidence.
- Files without a locally available supported grammar retain
  `extraction_method=text_index` and `structural_parse=false`.
- Source paths and line ranges are preserved for dashboard navigation.

## Validation

The default structural parser tests use deterministic fake parser nodes to
validate extraction without network access. An additional integration test
uses the actual C++, JavaScript, Java, Kotlin, and Go grammars when those
grammars are already cached locally; it skips when the optional package or
grammar cache is unavailable. The Go adapter only emits `struct` and
`interface` records for matching Go type declarations, not aliases or named
primitive types.

For real-grammar validation, install the optional extra and prepare the
grammars as described above, then run:

```powershell
python -m pytest tests/phase1/test_structural_parser.py tests/phase1/test_multi_language.py tests/phase1/test_unified_symbols.py tests/phase1/test_unified_graph_dashboard.py -v
```

Then run the full suite:

```powershell
python -m pytest -v
```

## Cross-file resolution

The ingestion pass now performs conservative repository-local resolution after
structural extraction:

- Relative JavaScript/TypeScript imports and C/C++ includes are matched to
  indexed source files.
- Package-style imports are normalized where their path maps unambiguously to
  a repository file; Go files in the same directory are treated as one package.
- Calls and inheritance references are linked only when exactly one matching
  declaration is visible in the source file's own scope or imported files.
- Structural inheritance extraction now covers C++ base classes, Java
  superclass/interfaces, TypeScript extends/implements clauses, Kotlin
  delegation supertypes, and Rust trait implementations. Rust trait
  implementations are represented as an INHERITS edge from the impl record to
  the trait; Go embedding is not treated as inheritance.
- External dependencies, missing imports, and ambiguous targets remain
  unresolved in the unified IR. No edge is created from a name match alone.
  Inheritance extraction is syntax-specific and conservative; unsupported
  language constructs remain unresolved rather than being guessed.
- Python continues to use its existing AST and graph resolution path; this
  pass does not alter Python resolution behavior.

The resolver annotates successful references with a resolution reason in
relationship metadata. Its summary is available as
`parse_result.resolution_counts`.

Validate it with:

```powershell
python -m pytest tests/phase1/test_cross_file_resolver.py tests/phase1/test_unified_symbols.py tests/phase1/test_unified_graph_dashboard.py -v
```
