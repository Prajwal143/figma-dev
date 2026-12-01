# VISION.md — Architecture & Design

**Project:** figma-dev | **Version:** 2.3 | **Updated:** November 2026

---

## Purpose

A local, host-neutral MCP workflow that:

- Bridges **Figma Desktop** (plugin) with any MCP host
- Serves extracted design data, codebase context, and deterministic reviews
- Lets the **host agent** write or modify production UI/code artifacts that match
  the existing codebase's framework, tokens, imports, and conventions
- Runs no model of its own — no LLM SDK, no API keys, no RAG

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│  Figma Desktop                                                      │
│  ┌──────────────────────────────────────────┐                      │
│  │  figma-plugin/  (TypeScript)             │                      │
│  │  • Multi-select extraction               │                      │
│  │  • Component variants + annotations      │                      │
│  │  • Node tree browser UI (tabbed)         │                      │
│  └──────────────────┬───────────────────────┘                      │
└─────────────────────┼───────────────────────────────────────────────┘
                      │ WebSocket  ws://localhost:8000/ws
                      ▼
┌─────────────────────────────────────────────────────────────────────┐
│  Python FastAPI  (:8000)   ai-service/main.py                       │
│                                                                     │
│  WebSocket /ws       ← receives plugin data, persists to store      │
│  POST /request       ← round-trip requests to the open plugin       │
│  GET  /nodes*        ← plugin store API (list / node / node image)  │
│  GET  /health        ← service + plugin store status                │
│  POST /storage/clear ← guarded local storage clearing               │
│                                                                     │
│  Plugin store: .plugin_store.json  (persisted between restarts)     │
│  Data source: Figma Desktop plugin over WebSocket                   │
└────────────────────┬────────────────────────────────────────────────┘
                     │ HTTP (AI_SERVICE_URL)
                     ▼
┌─────────────────────────────────────────────────────────────────────┐
│  MCP Server  mcp_server.py   (launched via .vscode/mcp.json)        │
│                                                                     │
│  Tools (26):                                                        │
│    Figma extraction + normalized context                            │
│    styles + variables + screenshots                                 │
│    project scan + tokens + code graph                               │
│    deterministic reviews + file writes                              │
│    storage tools                                                    │
│    Works with any stdio MCP client                                  │
└────────────────────┬────────────────────────────────────────────────┘
                     │ MCP tool calls
                     ▼
       Any MCP host
       Claude / Cursor / OpenCode
       or another stdio-compatible client
       (writes the code with its own model)
```

---

## Project structure

```
figma-dev/
├── figma-plugin/               Figma Desktop plugin (TypeScript)
│   ├── src/code.ts             Plugin logic — multi-select, variants, annotations
│   ├── src/serializer.ts       Normalizer for design context
│   ├── ui.html                 Dark tabbed UI — Selection / Browse / History
│   ├── manifest.json
│   └── tsconfig.json
│
├── ai-service/                 Python FastAPI — single server for everything
│   ├── main.py                 WebSocket + HTTP endpoints + lifespan
│   ├── run_mcp.py              Cross-platform MCP stdio launcher
│   ├── mcp_server.py           MCP stdio server — 26 tools
│   ├── tests/                  Pure-python unit tests
│   ├── .env.example            Optional local config template
│   ├── requirements.txt
│   └── services/
│       ├── code_graph.py       Codebase graph index — navigate to exact files (~70% fewer tokens)
│       └── __init__.py
│
├── scripts/
│   ├── build-plugin.js         Compiles + bundles the Figma plugin (classic script)
│   └── run-python.js           Cross-platform Python finder (pip / uvicorn)
│
├── skills/
│   └── figma-to-component/
│       ├── SKILL.md            Host-agent workflow — Angular version table, layout rules,
│       │                       typography, states, output format
│       └── VISION.md           This file
│
├── .vscode/
│   └── mcp.json                MCP server registration (stdio → mcp_server.py)
│
├── .env                        Root env — AI_SERVICE_URL
├── .env.example
├── .gitignore
├── package.json                Scripts: build:plugin, build:ai, start:ai, build, start
├── figma-dev-workflow.drawio   Architecture diagram
├── AGENTS.md                   Agent registry
└── README.md                   Quick-start and full reference
```

---

## Data source

| Source | Availability | Cost | Variants/annotations |
|---|---|---|---|
| **Figma Desktop plugin (WebSocket)** | Local and persisted | Free | Full Dev Mode data |

The plugin store is persisted to `.plugin_store.json` so server restarts don't lose data.

---

## API endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Service status + plugin store summary |
| `POST` | `/storage/clear` | Guarded clearing of the plugin store |
| `WS` | `/ws` | Figma plugin WebSocket connection |
| `POST` | `/request` | Ask the open plugin for live selection / node / document extraction |
| `GET` | `/nodes` | Plugin store summary |
| `GET` | `/nodes/{id}` | Full node data (without base64 image) |
| `GET` | `/nodes/{id}/image` | Cached node image as data URI |

---

## How to run

```powershell
# 1. Install Python deps
pip install -r ai-service/requirements.txt

# 2. Build everything and start the server (FastAPI + MCP)
npm start             # build + → http://localhost:8000

# 3. Figma plugin
# Figma Desktop → Plugins → Development → Import plugin from manifest
# → figma-plugin/manifest.json
```

---

## Environment variables

`ai-service/.env` (optional):

| Variable | Default | Purpose |
|---|---|---|
| `AI_SERVICE_URL` | `http://127.0.0.1:8000` | Used by the MCP bridge |
| `MCP_HTTP_TIMEOUT` | `360` | MCP bridge → FastAPI timeout (seconds) |

Root `.env`:

| Variable | Default | Purpose |
|---|---|---|
| `AI_SERVICE_URL` | `http://localhost:8000` | Used by the MCP server |

---

## What was removed (v1 → v2)

| Removed | Reason |
|---|---|
| `src/` NestJS orchestration layer | Replaced entirely by FastAPI + MCP server |
| `dist/` NestJS build output | No longer needed |
| `build/` old output | Stale |
| `bin/cli/` wrong subdirectory | Build was misconfigured — fixed |
| `services/ollama.py` stub | Superseded by the MCP-only workflow |
| `test_groq.py` | One-off test file |
| NestJS deps (`@nestjs/*`, `rxjs`, `ws`, `axios`…) | All removed from `package.json` |

## What was removed (v2 → v2.2)

| Removed | Reason |
|---|---|
| `ai-service/agent.py` standalone CLI | MCP-only workflow — hosts apply file operations themselves |
| `/chat` endpoint | Standalone-agent conversation loop only |
| `/fix`, `/spec`, `/scaffold`, `/code-graph/*` endpoints | Only used by the standalone agent; MCP tools run the code graph in-process |
| `scripts/run-agent.js`, `scripts/build-cli.js`, `bin/figma-dev.js` | CLI launchers |
| `_patch_agent.py` | One-shot migration artifact, already applied |

## What was removed (v2.2 → v2.3)

| Removed | Reason |
|---|---|
| `services/llm.py` (OpenCode CLI client) | The service no longer calls a model |
| `services/rag.py` + ChromaDB dependency | No RAG; no embeddings/onnxruntime |
| `services/figma_css.py`, `import_fixer.py`, `framework_detector.py` | Only used by generation |
| `POST /generate`, `POST /task`, `GET /models` | Generation endpoints |
| MCP tools `generate_component`, `run_coding_task`, `list_models` | Host writes code itself |
| `OPENCODE_*` / `CHROMA_PATH` env vars | No model backend or RAG |
| `python-multipart` dependency | Unused |
| `tests/test_opencode_backend.py` | Tested the removed LLM backend |
