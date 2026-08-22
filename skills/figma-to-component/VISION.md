# VISION.md — Architecture & Design

**Project:** figma-dev | **Version:** 2.1 | **Updated:** August 2026

---

## Purpose

A local, host-neutral agentic workflow that:

- Bridges **Figma Desktop** (plugin) with any MCP host and an independent CLI
- Routes model calls through the authenticated OpenCode installation
- Generates or modifies production UI/code artifacts that match the existing codebase's framework, tokens, imports, and conventions
- Supports any model exposed by `opencode models`, selected per request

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
│  GET  /health        ← OpenCode + ChromaDB status                    │
│  GET  /models        ← live OpenCode model catalog                  │
│  POST /generate      ← component generation with project context    │
│  POST /storage/clear ← guarded local storage clearing               │
│  POST /fix           ← code repair loop                             │
│  POST /task          ← create/modify project files                  │
│                                                                     │
│  Plugin store: .plugin_store.json  (persisted between restarts)     │
│  Data source: Figma Desktop plugin over WebSocket                   │
└────────────────────┬────────────────────────────────────────────────┘
                     ├───────────────────────────────────────────┐
                     ▼                                                ▼
┌────────────────────────────────────┐  ┌─────────────────────────────────────────┐
│  Independent CLI  agent.py         │  │  MCP Server  mcp_server.py             │
│  python agent.py [project?]        │  │  (launched via .vscode/mcp.json)        │
│                                    │  │                                         │
│  8-stage autonomous pipeline:       │  │  Tools (29):                             │
│  health → node → project context    │  │  Figma extraction + normalized context   │
│  target resolution → generation     │  │  styles + variables + screenshots        │
│  review → create/modify write        │  │  project scan + tokens + code graph      │
│  No MCP host required.             │  │  create/modify tasks + reviews + writes  │
│  No extensions needed.             │  │  OpenCode model catalog + storage tools  │
│                                    │  │  Works with any stdio MCP client         │
└────────────────────────────────────┘  │                                         │
                                        │                                         │
                                        └────────────────┬────────────────────────┘
                                                         │ MCP tool calls
                                                         ▼
                                          Any MCP host
                                           Claude / Cursor / OpenCode
                                           or another stdio-compatible client
```

---

## Project structure

```
figma-dev/
├── figma-plugin/               Figma Desktop plugin (TypeScript)
│   ├── src/code.ts             Plugin logic — multi-select, variants, annotations
│   ├── ui.html                 Dark tabbed UI — Selection / Browse / History
│   ├── manifest.json
│   └── tsconfig.json
│
├── ai-service/                 Python FastAPI — single server for everything
│   ├── main.py                 WebSocket + all HTTP endpoints + lifespan
│   ├── run_mcp.py              Cross-platform MCP stdio launcher
│   ├── mcp_server.py           MCP stdio server — 29 tools
│   ├── agent.py                Independent CLI — full pipeline, no MCP host
│   ├── .env                    Local config (never committed)
│   ├── .env.example            Template
│   ├── requirements.txt
│   └── services/
│       ├── llm.py              OpenCode execution + model catalog + project context
│       ├── rag.py              ChromaDB few-shot retrieval
│       ├── code_graph.py       Codebase graph index — navigate to exact files (~70% fewer tokens)
│       ├── import_fixer.py     Angular import injection (40+ symbols)
│       ├── framework_detector.py
│       └── __init__.py
│
├── scripts/
│   ├── run-agent.js             Cross-platform standalone-agent launcher
│   └── build-cli.js             Builds the npm CLI launcher
│
├── bin/                        Generated CLI (gitignored)
│   └── figma-dev.js
│
├── skills/
│   └── figma-to-component/
│       └── SKILL.md            LLM prompt — Angular version table, layout rules,
│                               typography, states, output format
│
├── .vscode/
│   └── mcp.json                MCP server registration (stdio → mcp_server.py)
│
├── .env                        Root env — AI_SERVICE_URL
├── .env.example
├── .gitignore
├── package.json                Scripts: build:cli, agent, cli, build:plugin, build:ai, start:ai
├── AGENTS.md                   Agent registry
├── VISION.md                   This file
└── README.md                   Quick-start and full reference
```

---

## Data source

| Source | Availability | Cost | Variants/annotations |
|---|---|---|---|
| **Figma Desktop plugin (WebSocket)** | Local and persisted | Free | Full Dev Mode data |

The plugin store is persisted to `.plugin_store.json` so server restarts don't lose data.

---

## OpenCode model selection

OpenCode owns provider authentication. Use `opencode models` to list IDs.
Set `OPENCODE_MODEL` for a default, or pass `model` to generation requests.
The MCP host may independently choose its own reasoning model when it writes code directly.

---

## API endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Full status: OpenCode, ChromaDB, plugin store |
| `GET` | `/models` | Current OpenCode model catalog |
| `POST` | `/storage/clear` | Guarded clearing of plugin-store or RAG storage |
| `WS` | `/ws` | Figma plugin WebSocket connection |
| `POST` | `/generate` | OpenCode component generation with injected project context |
| `POST` | `/fix` | LLM error repair loop |
| `POST` | `/scaffold` | Empty component scaffold |
| `POST` | `/task` | OpenCode task generation with create/modify file operations |

---

## How to run

```powershell
# 1. Install Python deps
pip install -r ai-service/requirements.txt

# 2. Build everything and start the server (FastAPI + MCP)
npm start             # build + → http://localhost:8000

# 3. Build the CLI (optional)
npm run build:cli
npm link             # makes `figma-dev` global

# 4. Build the Figma plugin
npm run build:plugin
# Figma Desktop → Plugins → Development → Import plugin from manifest
# → figma-plugin/manifest.json
```

---

## Environment variables

All in `ai-service/.env`:

| Variable | Default | Purpose |
|---|---|---|
| `OPENCODE_MODEL` | `github-copilot/gpt-5.6-luna` | Default `provider/model`; override per request |
| `OPENCODE_BIN` | `opencode` | OpenCode executable or full path |
| `OPENCODE_AGENT` | `plan` | OpenCode agent used by the backend |
| `OPENCODE_TIMEOUT` | `300` | Completion timeout in seconds |
| `CHROMA_PATH` | `.chromadb` | ChromaDB storage path |

Root `.env`:

| Variable | Default | Purpose |
|---|---|---|
| `AI_SERVICE_URL` | `http://localhost:8000` | Used by MCP server + CLI |

---

## What was removed (v1 → v2)

| Removed | Reason |
|---|---|
| `src/` NestJS orchestration layer | Replaced entirely by FastAPI + MCP server |
| `dist/` NestJS build output | No longer needed |
| `build/` old output | Stale |
| `bin/cli/` wrong subdirectory | Build was misconfigured — fixed |
| `services/ollama.py` stub | Superseded by `llm.py` OpenAI-compat client |
| `test_groq.py` | One-off test file |
| NestJS deps (`@nestjs/*`, `rxjs`, `ws`, `axios`…) | All removed from `package.json` |
