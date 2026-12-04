# Mixed-language Code-Archon demo

This small repository is designed to demonstrate a request flow across React/TSX, TypeScript, and Go.

## Suggested investigation

> Trace the create-order flow from the React UI through the TypeScript client into the Go HTTP handler and service. Identify where validation happens and where the order is saved. Cite the source files and line numbers.

## Run from the Code-Archon repository root

Install the project and optional structural parsers if you have not already:

```powershell
python -m pip install -e ".[dev,structural]"
```

Configure `GROQ_API_KEY` and `LLM_MODEL` in your local `.env` if you want LLM-powered planning and verification. Neo4j is optional; Code-Archon can fall back to its in-memory graph store.

Run the investigation:

```powershell
archon investigate examples/mixed_language_demo --goal "Trace the create-order flow from the React UI through the TypeScript client into the Go HTTP handler and service. Identify validation and persistence points." --max-iter 12 --output output/mixed-language-demo
```

Or, without installing the console script:

```powershell
python -m archon.cli investigate examples/mixed_language_demo --goal "Trace the create-order flow from the React UI through the TypeScript client into the Go HTTP handler and service. Identify validation and persistence points." --max-iter 12 --output output/mixed-language-demo
```

Open `output/mixed-language-demo/index.html` after the run. The generated dashboard is self-contained and can be opened locally in a browser.

The demo intentionally keeps the application small. It is a showcase fixture, not a production order-processing service.
