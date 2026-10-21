# AGENTS.md — Agent Registry

**Project:** figma-dev | **Version:** 2.2 | **Updated:** October 2026

---

## Overview

Three agents cooperate to translate a Figma design into a production component.
Each has a single responsibility, defined inputs/outputs, and hard boundaries.

```
Designer selects node in Figma Desktop
    │
    ▼
FigmaExtractorAgent  (Figma plugin sandbox)
    │  WebSocket  ws://localhost:8000/ws
    ▼
FastAPIServer  (:8000)  →  plugin store (.plugin_store.json)
    │  stdout/stdin (MCP protocol)
    ▼
MCPAgent  (mcp_server.py — 29 tools)
    │  MCP tool calls
    ▼
Any MCP host: Claude, Cursor, OpenCode,
or another compatible client
    │  calls tools or writes files
    ▼
    Component files written to project
```

---

## Agent 1 — FigmaExtractorAgent

| Field | Value |
|---|---|
| **Runtime** | Figma Desktop plugin sandbox (TypeScript) |
| **Source** | `figma-plugin/src/code.ts` + `figma-plugin/ui.html` |
| **Role** | Extracts selected node(s) — layout, CSS, variables, variants, dev-mode annotations, PNG |
| **Transport** | WebSocket push to `ws://localhost:8000/ws` |
| **UI** | Dark tabbed panel: Selection (live selection change), Browse (page tree), History |
| **Output** | `{ nodeId, nodeName, nodeType, fileKey, metadata, designContext, base64Image, cssProperties, variables, variants, annotations, description, pageName }` |
| **Boundary** | ❌ No AI calls. ❌ No disk writes. ❌ No HTTP from plugin sandbox. |

---

## Agent 2 — FastAPIServer

| Field | Value |
|---|---|
| **Runtime** | Python FastAPI (:8000) |
| **Source** | `ai-service/main.py` |
| **Role** | Single server — receives plugin data, serves all endpoints, owns the plugin store |
| **Endpoints** | `WS /ws`, `GET /health`, `GET /models`, `POST /request`, `GET /nodes*`, `POST /generate`, `POST /task`, `POST /storage/clear` |
| **Plugin store** | In-memory dict, persisted to `.plugin_store.json` on each write |
| **Data source** | Local Figma Desktop plugin over WebSocket; persisted in `.plugin_store.json` |
| **Services** | `llm.py` (OpenCode CLI + project context), `rag.py` (ChromaDB), `figma_css.py`, `import_fixer.py`, `framework_detector.py`, `code_graph.py` |
| **LLM** | OpenCode only; model IDs are discovered with `opencode models` and selectable per request |
| **Boundary** | ❌ No direct MCP protocol. ❌ No disk writes outside `.plugin_store.json`. |

---

## Agent 3 — MCPAgent

| Field | Value |
|---|---|
| **Runtime** | Python stdio process launched by any MCP client |
| **Source** | `ai-service/run_mcp.py` → `ai-service/mcp_server.py` |
| **Role** | Host-neutral bridge between MCP clients and the plugin store / FastAPI server |
| **Transport** | stdio (MCP protocol) |
| **Env** | `AI_SERVICE_URL=http://localhost:8000` |

### Tools (29)

| # | Tool | Description |
|---|---|---|
| 0 | `list_models(refresh?)` | List models exposed by OpenCode |
| 1 | `clear_storage(target, confirm)` | Guarded clearing of plugin-store and RAG storage |
| 2 | `get_figma_data(url)` | Resolve a Figma URL against the local plugin store |
| 3 | `get_document()` | Get the normalized current Figma page |
| 4 | `get_selection()` | Get normalized live selection data |
| 5 | `get_nodes(node_ids)` | Batch normalized node retrieval |
| 6 | `get_metadata(depth?)` | Get a lightweight node tree |
| 7 | `get_design_context(node_ids?, depth?)` | Get normalized layout, typography, styles, and components |
| 8 | `get_styles()` | Get local Figma styles |
| 9 | `get_variable_defs()` | Get Figma variables and modes |
| 10 | `get_screenshot(...)` | Export PNG/JPG/SVG/PDF with native MCP images |
| 11 | `save_screenshots(...)` | Save exports below the working directory |
| 12 | `list_nodes()` | List all nodes in the plugin store |
| 13 | `get_node(id)` | Simplified metadata, CSS, variables, children |
| 14 | `analyze_node(id)` | Deterministic compact design brief from Figma metadata |
| 15 | `figma_request_selection()` | Request fresh live selection extraction |
| 16 | `figma_request_node(id)` | Request fresh live node extraction |
| 17 | `get_node_image_url(id)` | Retrieve a cached node image data URI |
| 18 | `scan_project(path)` | Detect framework and build the code graph |
| 19 | `build_code_graph(path)` | Parse entire codebase into graph index |
| 20 | `query_code_graph(path, query)` | Find components/modules/services by keyword |
| 21 | `get_component_context(sel, path)` | Get exact files to read for a target |
| 22 | `get_existing_component(name, path)` | Read a component for pattern matching |
| 23 | `get_design_tokens(path)` | Extract `--css-custom-properties` from project SCSS/CSS |
| 24 | `generate_component(id, model?)` | Calls `/generate` with an optional OpenCode model |
| 25 | `run_coding_task(task, path, model?)` | Calls `/task` with create/modify operations |
| 26 | `review_design_match(id,…)` | Rule-based comparison against Figma metadata |
| 27 | `review_code_quality(…)` | P0/P1/P2 code-quality review |
| 28 | `write_component_files(…)` | Write generated component files to the project folder |

**Node data simplification:** `_simplify_node()` strips zero/default values and flattens fills/typography → ~70% size reduction before sending to an MCP host.

**Code graph:** `build_code_graph()` parses `.component.ts`, `.module.ts`, `.service.ts` into a lightweight JSON graph. Subsequent calls to `query_code_graph()` / `get_component_context()` navigate by selector → returning 3-6 exact file paths instead of scanning 200+ files.

| **Boundary** | ❌ No direct LLM calls in the MCP bridge. Generation tools call FastAPI, whose only backend is OpenCode. ❌ No direct ChromaDB access. |

---

## Agent 4 — Host Agent

| Field | Value |
|---|---|
| **Runtime** | Any MCP client: Claude Code, Cursor, OpenCode, or another compatible host |
| **Role** | Orchestrates MCP data tools, writes code directly, or delegates to the FastAPI generation endpoints |
| **Instructions** | `mcp_server.py` `instructions=` block + `skills/figma-to-component/SKILL.md` |
| **Trigger** | Host-specific command or natural-language request |
| **LLM key required** | ❌ No separate key in this service — OpenCode owns model/auth configuration. |

### Mandatory workflow

```
0. list_nodes() / figma_request_selection()  ← discover extracted or live data
1. get_node() + get_design_context()         → design metadata and normalized context
2. scan_project(projectPath)                 → framework and conventions
3. query_code_graph() + get_component_context() → relevant files
4. get_design_tokens() + get_existing_component() → tokens and patterns
5. Resolve target: existing file modification or new artifact path
6. Write or delegate code generation
7. review_design_match() + review_code_quality()
8. fix P0/P1 and write files
```

| **Boundary** | ❌ Never invents CSS values or token names. ❌ MCP clients are not required to use the FastAPI LLM. ❌ Destructive writes require host/user approval. |

---

## Environment variables

### `ai-service/.env`

OpenCode owns authentication and the model catalog. See `ai-service/.env.example`.

| Variable | Default | Description |
|---|---|---|
| `OPENCODE_MODEL` | `github-copilot/gpt-5.6-luna` | Default model ID; override per request with `model` |
| `OPENCODE_BIN` | `opencode` | OpenCode executable |
| `OPENCODE_WSL_BIN` | `/root/.opencode/bin/opencode` | OpenCode executable inside WSL |
| `OPENCODE_TIMEOUT` | `300` | Completion timeout in seconds |
| `OPENCODE_AGENT` | `plan` | OpenCode agent |
| `CHROMA_PATH` | `.chromadb` | ChromaDB directory (RAG) |

### `.env` (root)

| Variable | Default | Agent |
|---|---|---|
| `AI_SERVICE_URL` | `http://localhost:8000` | MCPAgent |
