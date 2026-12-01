# VISION.md — Architecture & Design

**Project:** figma-dev | **Version:** 2.3 | **Updated:** November 2026

> `package.json` says `2.2.0`; FastAPI `2.3.0`. Version drift; this doc tracks **2.3**.

---

## Purpose

A local, host-neutral MCP workflow that:

- Bridges **Figma Desktop** (plugin) with any MCP host
- Serves extracted design data, codebase context, **RAG retrieval (ChromaDB)**, and deterministic reviews
- Lets the **host agent** write or modify production UI/code artifacts matching framework/tokens/conventions
- **Runs no LLM / no generative model** — no LLM SDK, no API keys. Only ChromaDB's **local CPU embedding** model (`all-MiniLM-L6-v2`, no key) for RAG retrieval. RAG + storage are supported.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│  Figma Desktop — figma-plugin/ (TypeScript)                         │
│  • Multi-select • variants + annotations • tabbed node browser      │
└─────────────────────────┬───────────────────────────────────────────┘
                          │ WebSocket ws://localhost:8000/ws
                          ▼
┌─────────────────────────────────────────────────────────────────────┐
│  FastAPI (:8000)  ai-service/main.py                                │
│  WS /ws · POST /request · GET /nodes* · POST /storage/clear · /health│
│  Plugin store .plugin_store.json (non-atomic; base64 stored)        │
└─────────────────────────┬───────────────────────────────────────────┘
                          │ HTTP (AI_SERVICE_URL)                          │
                          ▼                                                │
┌─────────────────────────────────────────────────────────────────────┐
│  MCP Server mcp_server.py (stdio) — 29 tools                        │
│  data + codebase context + deterministic review + file write        │
│  ChromaDB RAG .chromadb (local embeddings; no LLM)                   │
│  code graph .figma_dev_graph.json (services/code_graph.py)          │
└─────────────────────────┬───────────────────────────────────────────┘
                          │ MCP tool calls                               │
                          ▼                                              │
       Any MCP host — Claude / Cursor / OpenCode / any stdio client    │
       (writes the code with its own model)                             │
```

---

## Project structure

```
figma-dev/
├── figma-plugin/            TS plugin (code.ts, serializer.ts, ui.html, manifest.json, dist/code.js)
├── ai-service/
│   ├── main.py              FastAPI WS+HTTP + plugin store
│   ├── run_mcp.py           stdio launcher
│   ├── mcp_server.py        MCP stdio — 29 tools (no LLM; RAG)
│   ├── requirements.txt     fastapi, uvicorn[standard], python-dotenv, pydantic, mcp[cli], chromadb
│   └── services/
│       ├── code_graph.py    Angular/React graph → .figma_dev_graph.json
│       └── rag.py           ChromaDB RAGService (DefaultEmbeddingFunction; local; no API key; no LLM)
├── scripts/ build-plugin.js + run-python.js
├── skills/figma-to-component/  SKILL.md + VISION.md
├── .vscode/mcp.json         MCP stdio registration (→ ai-service/.venv313 python + run_mcp.py)
├── .env.example / ai-service/.env.example   (AI_SERVICE_URL, MCP_HTTP_TIMEOUT, CHROMA_PATH; no keys)
├── package.json             build:plugin, build:ai, start:ai, build, start
├── figma-dev-workflow.drawio
├── AGENTS.md
└── README.md
```

---

## Data source

| Source | Availability | Cost | Variants/annotations |
|---|---|---|---|
| **Figma Desktop plugin (WebSocket)** | Local + persisted `.plugin_store.json` | Free | Full Dev Mode |

**Storage / retrieval (allowed; no LLM):** `.plugin_store.json`, `.figma_dev_graph.json`, `.chromadb`. **No generative model.** 

**MCP connection:** `.vscode/mcp.json`→`.venv313/Scripts/python.exe run_mcp.py`. `.venv313` **gitignored**; recreate + `pip install`. FastAPI :8000 + plugin required. **chromadb needs Python 3.13** (3.15 fails; no compiler). Windows `npm.cmd`. Embedding model downloads ~80MB once. 

**Original `rag.py` note:** restored. It uses `DefaultEmbeddingFunction`. If strict "no AI model at all" reading, swap to keyword retrieval — but user chose original ChromaDB RAG. Still **no LLM**. 

---

## How to run

```powershell
python -m venv ai-service/.venv313        # or py -3.13; .venv313 gitignored
ai-service/.venv313/Scripts/python.exe -m pip install -r ai-service/requirements.txt
npm.cmd run build:plugin                  # figma-plugin/dist/code.js
npm.cmd start                             # build + pip + FastAPI :8000
# Figma Desktop → Plugins → Development → Import plugin from manifest → figma-plugin/manifest.json
# FastAPI :8000 + plugin open for MCP; first RAG use downloads embedding model
```

---

## Honest status

- **No LLM.** Local embedding for RAG only. No API keys. 
- `write_component_files` **unsandboxed**; `.plugin_store.json` **non-atomic**; `python main.py` `0.0.0.0`+no-auth; `metadata` JSON string. **[not fixed]**
- Angular `@if (`, version, `UltraLight`, reactions, SCSS depth, React checks. **[not fixed]**
- **No tests / CI / lint.** **No `ai-service/tests/`.** 
- **Version drift.** **Doc drift corrected here.** 

---

## Removal history

**v1→v2:** NestJS `src/`, `dist`,`build`,`bin/cli`, `services/ollama.py`, `test_groq.py`, NestJS deps.
**v2→v2.2:** `ai-service/agent.py`, `/chat`, `/fix`,`/spec`,`/scaffold`,`/code-graph/*`, `scripts/run-agent.js`,`build-cli.js`,`bin/figma-dev.js`, `_patch_agent.py`. (+`run-python.js`? no—kept; see note. `scripts/run-python.js` present.)
**v2.2→v2.3 (commit 42840cd):** `services/llm.py`, `services/rag.py`, `services/figma_css.py`, `services/framework_detector.py`, `services/import_fixer.py`, `tests/test_opencode_backend.py`; endpoints `/generate`,`/task`,`/models`; MCP `generate_component`,`run_creating_task`,`list_models`; `chromadb`+`python-multipart` deps; `OPENCODE_*`,`CHROMA_PATH`. Kept **26** data-only tools; no model calls.
**RAG re-added (current):** `services/rag.py` + `chromadb` + `CHROMA_PATH` + `.chromadb` restored; MCP tools `rag_store`,`rag_retrieve`,`rag_clear` + `clear_storage(target=rag\|all)`. **No LLM**; local embedding. → **29 tools**.