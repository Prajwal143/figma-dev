# AGENTS.md — Agent Registry

**Project:** figma-dev | **Version:** 2.3 | **Updated:** November 2026

> Note: `package.json` says `2.2.0`; FastAPI `version="2.3.0"`. Version drift; this doc tracks **2.3**.

---

## Overview

Three agents cooperate to translate a Figma design into a production component.
Each has a single responsibility, defined inputs/outputs, and hard boundaries.

This project is a **data-only service**: it extracts design data, provides
codebase context + **RAG retrieval** + deterministic reviews + a file writer,
and the host agent writes the code. **No LLM is called.** No model backend API
keys. The only model used is ChromaDB's **local CPU embedding** model for RAG
(`all-MiniLM-L6-v2`, no API key, not generative). RAG + storage are supported.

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
    │  ┌─ plugin store (FastAPI /nodes*)
    │  ├─ code graph (.figma_dev_graph.json)
    │  └─ ChromaDB RAG (.chromadb, local embeddings; no LLM)
    ▼
Any MCP host: Claude, Cursor, OpenCode, or another compatible client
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
| **UI** | Dark tabbed panel: Selection, Browse, History (session-only, last 30); Copy prompt |
| **Output** | `{ nodeId, nodeName, nodeType, fileKey, metadata(JSON string!), designContext, base64Image, exportedSvg, cssProperties, variables, variableCollections, namedStyles, variants, componentPropertyDefinitions, annotations, description, pageName, pageId }` |
| **Boundary** | ❌ No AI calls. ❌ No disk writes (Figma sandbox; **no `.plugin_store.json` from plugin**; persistence is FastAPI's job). ❌ No HTTP from plugin sandbox except WS to FastAPI. |

---

## Agent 2 — FastAPIServer

| Field | Value |
|---|---|
| **Runtime** | Python FastAPI (:8000) |
| **Source** | `ai-service/main.py` |
| **Role** | Receives plugin data, serves store/request endpoints, owns `.plugin_store.json` |
| **Endpoints** | `WS /ws`, `GET /health`, `POST /request`, `GET /nodes*`, `POST /storage/clear` |
| **Plugin store** | In-memory dict, persisted `.plugin_store.json`. **Non-atomic write on every message; base64 stored.** |
| **Data source** | Local Figma Desktop plugin over WebSocket; persisted |
| **Model backend** | ❌ None — **no LLM, no generation endpoints** |
| **Bind** | `npm run start:ai`→`uvicorn` `127.0.0.1`; `python main.py`→`0.0.0.0`, **no auth** (noted) |
| **Boundary** | ❌ No direct MCP protocol. (RAG is in MCP process, not FastAPI.) |

---

## Agent 3 — MCPAgent

| Field | Value |
|---|---|
| **Runtime** | Python stdio process launched by any MCP client |
| **Source** | `ai-service/run_mcp.py` → `ai-service/mcp_server.py` |
| **Role** | Host-neutral bridge: plugin store / FastAPI + codebase context + **ChromaDB RAG** + deterministic review + file writing |
| **Transport** | stdio (MCP protocol) |
| **Env** | `AI_SERVICE_URL=http://127.0.0.1:8000`, `MCP_HTTP_TIMEOUT=360`, `CHROMA_PATH=.chromadb` |

### Tools (29)

**Storage (1)** `clear_storage(target=plugin_store\|rag\|all, confirm=true)`

**RAG — ChromaDB, no LLM (3)** `rag_store(metadata, code, component_name, framework)`, `rag_retrieve(metadata, n_results=3)`, `rag_clear(confirm=true)`

**Figma data (16)** `get_figma_data`, `list_nodes`, `get_node`, `get_nodes`, `get_document`, `get_selection`, `get_metadata`, `get_design_context`, `get_styles`, `get_variable_defs`, `get_node_image_url`, `get_screenshot`, `save_screenshots`, `analyze_node`, `figma_request_selection`, `figma_request_node`

**Project (3)** `scan_project`, `get_existing_component`, `get_design_tokens`

**Code graph (3)** `build_code_graph`, `query_code_graph`, `get_component_context`

**Review (2)** `review_design_match`, `review_code_quality`

**Write (1)** `write_component_files`

**Node data simplification:** `_simplify_node()` strips zero/defaults, flattens fills/typography (~70% reduction).

**Code graph:** `services/code_graph.py` → `.figma_dev_graph.json`. **RAG:** `services/rag.py` ChromaDB + `DefaultEmbeddingFunction` (`all-MiniLM-L6-v2`, local; no API key; **no LLM**); retrieved code is returned to host.

**Boundary** ❌ No LLM / no generative model. ❌ No code generation — host writes; review tools deterministic rules. RAG retrieval only. `write_component_files` **not sandboxed** (noted); `save_screenshots` is.

---

## Agent 4 — Host Agent

| Field | Value |
|---|---|
| **Runtime** | Any MCP client |
| **Role** | Orchestrates tools, writes code itself (its own model) |
| **Instructions** | `mcp_server.py` `instructions=` + `skills/figma-to-component/SKILL.md` |
| **LLM key required** | ❌ No key in this service — host brings its own model |

### Mandatory workflow
```
0. list_nodes() / figma_request_selection() / figma_request_node()
1. get_node() + get_design_context()          → metadata + normalized context
2. scan_project(projectPath)                  → framework, version, tokens, code graph
3. query_code_graph() + get_component_context() → relevant files
4. get_design_tokens() + get_existing_component() → tokens + patterns
5. (optional) rag_retrieve(metadata)          → similar stored examples (no LLM)
6. Resolve target: modify existing or new artifact
7. Write code yourself (host model)
8. review_design_match() + review_code_quality()
9. fix P0/P1 + write_component_files()  (+ optional rag_store())
```

**Boundary** ❌ Never invent CSS values/token names. ❌ No generation tool. Destructive writes (`write_component_files`, `clear_storage`, `save_screenshots`, `rag_clear`) require host/user approval + `confirm=true` where applicable.

---

## MCP connection (why it might not connect)

`.vscode/mcp.json` → `ai-service/.venv313/Scripts/python.exe ai-service/run_mcp.py`.
- **`.venv313` is gitignored/untracked.** If missing → not connected. Recreate: `python -m venv ai-service/.venv313` (Win: `py -3.13 -m venv ...`) + `pip install -r ai-service/requirements.txt`. **mcp must be importable.**
- `npm run build:ai` installs into chosen Python; `scripts/run-python.js` prefers `.venv313`, then `.venv`, then `py`/`python`; **does not create venv**; but `.vscode/mcp.json` hardcodes `.venv313`.
- **FastAPI :8000 must be running** (`npm run start:ai`) for store tools; **plugin open** for live tools.
- **Windows:** use `npm.cmd` (PowerShell blocks `npm.ps1`); `cmd.exe /c` in mcp.json. Earlier `No module named pip` in venv → `python -m ensurepip`. 
- **chromadb on Python 3.15 fails** (no `onnxruntime` wheel + no C compiler); **Python 3.13 recommended** (`.venv313`). RAG embedder downloads ~80MB `all-MiniLM-L6-v2` once to `~/.cache/chroma`. 

---

## Environment variables

`ai-service/.env` optional. `CHROMA_PATH` added for RAG. No LLM key. `python-dotenv`.

| Variable | Default | Description |
|---|---|---|
| `AI_SERVICE_URL` | `http://127.0.0.1:8000` | MCP bridge → FastAPI |
| `MCP_HTTP_TIMEOUT` | `360` | MCP→FastAPI timeout (s) |
| `CHROMA_PATH` | `.chromadb` | ChromaDB RAG store |

---

## Honest status

- **No LLM.** One **local embedding model** for RAG. 
- **No automated tests**; no CI/lint. **No `ai-service/tests/`** (README stale).
- **Version drift** (2.2.0 / 2.3 / 2.3.0).
- `write_component_files` unsandboxed; `.plugin_store.json` non-atomic; `0.0.0.0`+no-auth possible; `metadata` JSON string; `clear_storage` `all` also FastAPI-clears plugin store. 
- **Angular `@if (`/`@for (` + version + `UltraLight` + reactions + SCSS-depth + React checks** issues from analysis **not fixed**.