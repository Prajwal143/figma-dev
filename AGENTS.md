# AGENTS.md — Agent Registry

**Project:** figma-dev | **Version:** 2.3 | **Updated:** November 2026

---

## Overview

Three agents cooperate to translate a Figma design into a production component.
Each has a single responsibility, defined inputs/outputs, and hard boundaries.

This project is a **plain MCP service**: it extracts design data and codebase
context, and the host agent writes the code. No model backend, no API keys, no
code-generation endpoints.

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
MCPAgent  (mcp_server.py — 26 tools)
    │  MCP tool calls
    ▼
Any MCP host: Claude, Cursor, OpenCode,
or another compatible client
    │  writes code + calls write_component_files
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
| **Role** | Single server — receives plugin data, serves store/request endpoints, owns the plugin store |
| **Endpoints** | `WS /ws`, `GET /health`, `POST /request`, `GET /nodes*`, `POST /storage/clear` |
| **Plugin store** | In-memory dict, persisted to `.plugin_store.json` on each write |
| **Data source** | Local Figma Desktop plugin over WebSocket; persisted in `.plugin_store.json` |
| **Services** | `code_graph.py` (codebase index) only |
| **Model backend** | ❌ None — no LLM, no RAG, no generation endpoints |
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

### Tools (26)

| # | Tool | Description |
|---|---|---|
| 1 | `clear_storage(target, confirm)` | Guarded clearing of the plugin store |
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
| 24 | `review_design_match(id,…)` | Rule-based comparison against Figma metadata |
| 25 | `review_code_quality(…)` | P0/P1/P2 code-quality review |
| 26 | `write_component_files(…)` | Write host-authored component files to the project folder |

**Node data simplification:** `_simplify_node()` strips zero/default values and flattens fills/typography → ~70% size reduction before sending to an MCP host.

**Code graph:** `build_code_graph()` parses `.component.ts`, `.module.ts`, `.service.ts` into a lightweight JSON graph. Subsequent calls to `query_code_graph()` / `get_component_context()` navigate by selector → returning 3-6 exact file paths instead of scanning 200+ files.

| **Boundary** | ❌ No model calls anywhere. ❌ No code generation — review tools are deterministic rules. ❌ No direct ChromaDB/RAG access. |

---

## Agent 4 — Host Agent

| Field | Value |
|---|---|
| **Runtime** | Any MCP client: Claude Code, Cursor, OpenCode, or another compatible host |
| **Role** | Orchestrates MCP data tools and writes the code itself |
| **Instructions** | `mcp_server.py` `instructions=` block + `skills/figma-to-component/SKILL.md` |
| **Trigger** | Host-specific command or natural-language request |
| **LLM key required** | ❌ No key in this service — the host brings its own model. |

### Mandatory workflow

```
0. list_nodes() / figma_request_selection()  ← discover extracted or live data
1. get_node() + get_design_context()         → design metadata and normalized context
2. scan_project(projectPath)                 → framework and conventions
3. query_code_graph() + get_component_context() → relevant files
4. get_design_tokens() + get_existing_component() → tokens and patterns
5. Resolve target: existing file modification or new artifact path
6. Write the code yourself (host model)
7. review_design_match() + review_code_quality()
8. fix P0/P1 and write files
```

| **Boundary** | ❌ Never invents CSS values or token names. ❌ No generation tool to delegate to. ❌ Destructive writes require host/user approval. |

---

## Environment variables

### `ai-service/.env` (optional)

See `ai-service/.env.example`. No model/auth configuration exists.

| Variable | Default | Description |
|---|---|---|
| `AI_SERVICE_URL` | `http://127.0.0.1:8000` | Base URL used by the MCP bridge |
| `MCP_HTTP_TIMEOUT` | `360` | HTTP timeout (seconds) for MCP bridge → FastAPI calls |

### `.env` (root)

| Variable | Default | Agent |
|---|---|---|
| `AI_SERVICE_URL` | `http://localhost:8000` | MCPAgent |
