# figma-dev

> Figma → production UI/code artifacts — through any MCP host.

A local Figma extraction + codebase-context + retrieval layer. Use it from Claude
Code, Cursor, OpenCode, or any MCP client. The MCP server is **data-only**: it
serves design data, codebase context, deterministic reviews, a RAG store, and a
file writer. **No LLM is called**; your host agent writes the code with its own
model.

---

## How it works

```
Figma Desktop
    │  plugin extracts node (PNG + CSS + variables + variants)
    ▼
figma-dev plugin  ──WebSocket──►  FastAPI server (:8000)
                                       │  stores node in .plugin_store.json
                                       ▼
                     MCP server (mcp_server.py, stdio, 29 tools)
                           │
                           ├─ plugin store (FastAPI :8000/nodes*)
                           ├─ codebase scan + code graph (.figma_dev_graph.json)
                           └─ ChromaDB RAG (.chromadb, local embeddings; no LLM)
                           │
                           │  any MCP host
                           ▼
                  Host writes code → write_component_files()
```

**No LLM / no generative model runs inside this project** — no LLM SDK, no API
keys, no `/generate`. The only model used is ChromaDB's **local CPU embedding
model** (`all-MiniLM-L6-v2`, downloaded once, no API key) for **RAG retrieval**;
it does not generate text. Everything else is deterministic. The host agent
uses its own model to write code.

---

## Features

| Feature | Detail |
|---|---|
| **Figma Desktop plugin** | Multi-select, component variants, dev-mode annotations, node browser, session history |
| **MCP server (29 tools)** | Figma extraction, project context, code-graph navigation, rule-based review, **RAG**, file writing |
| **Host compatibility** | Stable stdio MCP contract for Claude Code, Cursor, OpenCode, any stdio client |
| **Code graph** | Parses codebase → `.figma_dev_graph.json`; agents navigate to exact 3-6 files (~70% fewer tokens) |
| **RAG (ChromaDB)** | `rag_store` / `rag_retrieve` / `rag_clear`; local embeddings; persisted `.chromadb`; no LLM, no API key |
| **Design analysis** | `analyze_node()` deterministic brief; `scan_project()` framework/version/token scan |
| **Angular version safety** | Detects Angular version → `*ngIf`/`*ngFor` (≤17) vs `@if`/`@for` (18+); (see notes below) |
| **Code review** | `review_design_match`, `review_code_quality` — deterministic rules, P0/P1/P2 |
| **Write to disk** | `write_component_files()` creates `.ts/.html/.scss` (Angular) or `.tsx` (React) |
| **Storage** | `clear_storage(target=plugin_store\|rag\|all, confirm=true)`; `.plugin_store.json`, `.figma_dev_graph.json`, `.chromadb` |

---

## Quick start

### Prerequisites

| Tool | Version | Install |
|---|---|---|
| Node.js | ≥ 18 | https://nodejs.org |
| Python | ≥ 3.11 (3.13 recommended, `.venv313`) | https://python.org |
| Figma Desktop | latest | https://figma.com/downloads |

### 1 — Install dependencies

```bash
git clone <repo>
cd figma-dev
npm install
# run-python.js prefers ai-service/.venv313, then .venv, then py/python on PATH; it does NOT create a venv
npm run build:ai        # pip install -r ai-service/requirements.txt on the chosen Python
```

> **MCP connection note:** `.vscode/mcp.json` launches
> `ai-service/.venv313/Scripts/python.exe ai-service/run_mcp.py`. That venv is
> **gitignored**. If MCP shows "not connected", recreate + provision it:
> ```bash
> python -m venv ai-service/.venv313   # or `py -3.13 -m venv ...` on Windows
> ai-service/.venv313/Scripts/python.exe -m pip install -r ai-service/requirements.txt
> ```
> On Windows prefer `npm.cmd` (PowerShell blocks `npm.ps1`).

### 2 — Configure environment (optional)

```bash
cp ai-service/.env.example ai-service/.env
```

```env
AI_SERVICE_URL=http://127.0.0.1:8000
MCP_HTTP_TIMEOUT=360
CHROMA_PATH=.chromadb          # ChromaDB RAG store
# No LLM API keys. The ChromaDB embedder is local; no key needed.
```

### 3 — Build and start

```bash
npm start                     # build:plugin + build:ai (pip install) + start FastAPI on :8000

# Or step by step:
npm run build:plugin          # bundles the Figma plugin
npm run build:ai              # installs Python dependencies into chosen venv
npm run start:ai              # FastAPI on http://127.0.0.1:8000
```

### 4 — Install the Figma plugin

1. Open **Figma Desktop** → **Plugins → Development → Import plugin from manifest…**
2. Select `figma-plugin/manifest.json`

### 5 — Connect an MCP client

`.vscode/mcp.json` registers the stdio server via `ai-service/run_mcp.py`. The
**FastAPI server must be running on :8000** for store-backed tools, and the
**Figma plugin must be open** for live tools. No LLM key in this service.

---

## Workflow

1. Open **Figma Desktop** → select component → **Plugins → figma-dev → Extract Selected**
2. Ask the MCP host to build/modify/review; it runs:
   discover (`list_nodes`/`figma_request_*`) → `get_design_context`/`get_screenshot` →
   `scan_project` → `query_code_graph`/`get_component_context` → `get_design_tokens`/
   `get_existing_component` → (optionally `rag_retrieve`) → host writes code →
   `review_design_match` + `review_code_quality` → fix P0/P1 → `write_component_files`
   (optionally `rag_store`) → report
3. Review the diff, run tests.

---

## MCP tools reference (29 tools)

| Group | Tools |
|---|---|
| **Storage** | `clear_storage(target=plugin_store\|rag\|all, confirm=true)` |
| **RAG (ChromaDB, no LLM)** | `rag_store(metadata, code, component_name, framework)`, `rag_retrieve(metadata, n_results=3)`, `rag_clear(confirm=true)` |
| **Figma data** | `get_figma_data`, `list_nodes`, `get_node`, `get_nodes`, `get_document`, `get_selection`, `get_metadata`, `get_design_context`, `get_styles`, `get_variable_defs`, `get_node_image_url`, `get_screenshot`, `save_screenshots`, `analyze_node`, `figma_request_selection`, `figma_request_node` |
| **Project** | `scan_project`, `get_existing_component`, `get_design_tokens` |
| **Code graph** | `build_code_graph`, `query_code_graph`, `get_component_context` |
| **Review** | `review_design_match`, `review_code_quality` |
| **Write** | `write_component_files` |

---

## Project structure

```
figma-dev/
├── figma-plugin/               Figma Desktop plugin (TypeScript)
│   ├── src/code.ts             Extraction, variants, annotations, protocol, UI messaging
│   ├── src/serializer.ts       Normalizer for design context
│   ├── ui.html                 Dark tabbed UI + WebSocket client
│   └── manifest.json
├── ai-service/                 Python FastAPI + MCP
│   ├── main.py                 FastAPI: WebSocket /ws, /request, /nodes*, /storage/clear, /health
│   ├── mcp_server.py           MCP stdio server — 29 tools (no model; RAG via ChromaDB)
│   ├── run_mcp.py              stdio launcher
│   ├── requirements.txt        fastapi, uvicorn, python-dotenv, pydantic, mcp[cli], chromadb
│   ├── services/code_graph.py  Codebase graph (~70% token reduction)
│   └── services/rag.py         ChromaDB RAGService (local embeddings; no LLM)
├── scripts/ build-plugin.js + run-python.js
├── skills/figma-to-component/  Host-agent workflow skill
├── .vscode/mcp.json            MCP stdio registration
├── figma-dev-workflow.drawio   Architecture diagram
└── AGENTS.md
```

---

## Honest status / known limitations

- **No LLM**; one **local embedding model** for RAG. Conflict to keep in mind: strict "no AI model at all" vs ChromaDB `DefaultEmbeddingFunction`. No generative model; no API key. (See earlier note.)
- `write_component_files` writes to `output_dir` — **not sandboxed**; no overwrite guard (unlike `save_screenshots`, which is). Use carefully. **[from analysis; not fixed]**
- `.plugin_store.json` written **non-atomically** on every message; `base64Image` stored. **[not fixed]**
- FastAPI `python main.py` binds `0.0.0.0`, no auth; npm `start:ai` uses `127.0.0.1`. **[not fixed]**
- `.plugin_store.json` `metadata` is a **JSON string**, not object. **[doc + code noted]**
- Angular `@if (`/`@for (` + version + `UltraLight` + reactions issues in my analysis remain **[not fixed]**. See recommendations.
- **No automated tests** in repo (none exist); CI/lint absent.
- **Version drift**: `package.json` 2.2.0 vs AGENTS/README 2.3 vs FastAPI 2.3.0.

---

## Health check

```bash
curl http://127.0.0.1:8000/health
```

## Troubleshooting

| Problem | Fix |
|---|---|
| **MCP not connected** | venv `.venv313` missing/not provisioned → recreate + `pip install -r ai-service/requirements.txt`; use `.venv313/Scripts/python.exe`; on Windows `npm.cmd`; ensure `mcp` package installed; reload host |
| **MCP tools fail / "Cannot reach AI service"** | Start FastAPI `npm run start:ai` (:8000); check `AI_SERVICE_URL` |
| **Live tools fail / no data** | Figma Desktop plugin open + **Extract Selected**; plugin connected to `ws://localhost:8000/ws` |
| `@if` generated for Angular ≤17 | scan/match version; scan currently uses fragile regex (noted) |
| **RAG fails** | `chromadb` installed; first use downloads ~80MB `all-MiniLM-L6-v2` to `~/.cache/chroma`; `CHROMA_PATH` writable; no API key needed; no LLM called |
| `npm.ps1` blocked (Windows) | use `npm.cmd` or `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| Plugin store empty | run plugin → Extract Selected |
| Node not found | extract it with the plugin |

---

## Privacy

Local-first. No outbound **model** calls; no API keys. Network: Figma↔plugin, `ws://localhost:8000`, one-time local ChromaDB embedding-model download. `__pycache__` ignored.