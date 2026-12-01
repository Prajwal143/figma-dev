# figma-dev

> Figma → production UI/code artifacts — through any MCP host.

A local Figma extraction and codebase-context layer. Use it from Claude Code,
Cursor, OpenCode, or any other MCP client. The MCP server is **data-only**: it
serves design data, codebase context, deterministic reviews, and a file writer.
Your host agent writes the code with its own model.

---

## How it works

```
Figma Desktop
    │  plugin extracts node (PNG + CSS + variables + variants)
    ▼
figma-dev plugin  ──WebSocket──►  FastAPI server (:8000)
                                       │  stores node in .plugin_store.json
                                       ▼
                     MCP server (mcp_server.py, stdio, 26 tools)
                          │
                          │  any MCP host
                          │  Claude, Cursor, OpenCode, etc.
                         ▼
                  Host writes code → write_component_files()
```

No model backend runs inside this project — no LLM SDK, no API keys, no RAG.

---

## Features

| Feature | Detail |
|---|---|
| **Figma Desktop plugin** | Multi-select, component variants, dev-mode annotations, node browser, extraction history |
| **MCP server (26 tools)** | Figma extraction, project context, code-graph navigation, rule-based review, file writing |
| **Host compatibility** | Stable stdio MCP contract for Claude Code, Cursor, OpenCode, and other MCP clients |
| **Code graph** | Parses entire codebase into a graph — agents navigate to exact 3-6 files (~70% fewer tokens) |
| **Design analysis** | `analyze_node()` returns a compact deterministic brief from extracted Figma metadata |
| **Codebase scanning** | Detects Angular version, template syntax, selector prefix, design tokens, existing components |
| **Angular version safety** | Auto-detects Angular ≤17 → enforces `*ngIf`/`*ngFor`, never `@if`/`@for` |
| **Code review** | Flags missing imports, memory leaks, a11y gaps, SCSS depth — P0/P1/P2 severity (deterministic rules) |
| **Write to disk** | `write_component_files()` — creates the component folder and all 3 files |
| **Figma URL input** | `get_figma_data(url)` — resolves links only against nodes already extracted by the plugin |
| **Storage management** | `clear_storage()` MCP tool clears extracted nodes with confirmation |

---

## Quick start

### Prerequisites

| Tool | Version | Install |
|---|---|---|
| Node.js | ≥ 18 | https://nodejs.org |
| Python | ≥ 3.11 | https://python.org |
| Figma Desktop | latest | https://figma.com/downloads |

### 1 — Install dependencies

```bash
git clone <repo>
cd figma-dev
npm install
pip install -r ai-service/requirements.txt
```

### 2 — Configure environment (optional)

```bash
cp ai-service/.env.example ai-service/.env
# Defaults are fine for local use; no model/auth configuration exists.
```

Key variables:

```env
AI_SERVICE_URL=http://127.0.0.1:8000
MCP_HTTP_TIMEOUT=360
```

### 3 — Build and start

```bash
npm start                     # builds the plugin, installs Python deps, starts FastAPI on :8000

# Or step by step:
npm run build:plugin          # bundles the Figma plugin for its runtime
npm run build:ai              # installs Python dependencies
npm run start:ai              # FastAPI on http://localhost:8000
```

`npm start` runs `npm run build` first: the classic-script Figma plugin bundle and
Python dependencies, then starts FastAPI on port `8000`.

### 4 — Install the Figma plugin

1. Open **Figma Desktop**
2. Menu → **Plugins** → **Development** → **Import plugin from manifest…**
3. Select `figma-plugin/manifest.json`

### 5 — Connect an MCP client

The `.vscode/mcp.json` is already configured for a local stdio MCP client.
Register the same server configuration with any compatible host. For OpenCode,
the global `opencode.jsonc` registers the server through `ai-service/run_mcp.py`.
Install the Python requirements into the interpreter that runs `run_mcp.py`
before using the MCP server.

---

## Workflow

1. Open **Figma Desktop** → select the component → **Plugins → figma-dev → Extract Selected**
2. In the MCP host of your choice, ask it to build, modify, or review the extracted design.
3. The host runs the MCP workflow:
   - reads the design data and normalized context
   - builds the code graph and scans design tokens
   - writes or modifies the files required by the task (host model)
   - self-reviews for pixel accuracy and code quality (P0/P1/P2)
   - writes the files to your project
4. Review the diff in VS Code, run your tests.

---

## MCP tools reference (26 tools)

| # | Tool | What it does |
|---|---|---|
| 1 | `clear_storage(target, confirm)` | Guarded clearing of the plugin store |
| 2 | `get_figma_data(url)` | Resolve a Figma URL against the local plugin store |
| 3 | `get_document()` | Get the normalized current Figma page |
| 4 | `get_selection()` | Get normalized live selection data |
| 5 | `get_nodes(node_ids)` | Batch normalized node retrieval |
| 6 | `get_metadata(depth?)` | Get a lightweight structural node tree |
| 7 | `get_design_context(node_ids?, depth?)` | Get normalized layout, typography, style, and component data |
| 8 | `get_styles()` | Get local Figma styles |
| 9 | `get_variable_defs()` | Get Figma variable collections and values |
| 10 | `get_screenshot(...)` | Export PNG/JPG/SVG/PDF with native MCP images |
| 11 | `save_screenshots(...)` | Save exports below the working directory |
| 12 | `list_nodes()` | Show all nodes extracted by the plugin |
| 13 | `get_node(id)` | Full metadata, simplified CSS, variables, children |
| 14 | `analyze_node(id)` | Deterministic design brief from extracted metadata |
| 15 | `figma_request_selection()` | Request fresh live selection extraction |
| 16 | `figma_request_node(id)` | Request fresh live node extraction |
| 17 | `get_node_image_url(id)` | Retrieve a cached node image data URI |
| 18 | `scan_project(path)` | Detect framework, conventions, syntax, and build the code graph |
| 19 | `build_code_graph(path)` | Parse the codebase into a graph |
| 20 | `query_code_graph(path, query)` | Find components/modules/services by keyword |
| 21 | `get_component_context(selector, path)` | Get exact files to read for a target |
| 22 | `get_existing_component(name, path)` | Read an existing component for pattern matching |
| 23 | `get_design_tokens(path)` | Extract CSS/SCSS custom properties |
| 24 | `review_design_match(id, ...)` | Compare host-authored code against Figma data |
| 25 | `review_code_quality(...)` | P0/P1/P2 code-quality review |
| 26 | `write_component_files(...)` | Write host-authored component files to disk |

---

## Project structure

```
figma-dev/
├── figma-plugin/               Figma Desktop plugin (TypeScript)
│   ├── src/code.ts             Plugin logic — extraction, multi-select, variants, annotations
│   ├── src/serializer.ts       Normalizer for design context
│   └── ui.html                 Dark tabbed UI — Selection / Browse / History
├── ai-service/                 Python FastAPI server
│   ├── main.py                 WebSocket, /request, /nodes*, /storage/clear, /health
│   ├── mcp_server.py           MCP stdio server — 26 tools
│   ├── .env.example            Optional local configuration
│   ├── tests/
│   └── services/
│       └── code_graph.py       Codebase graph parser (~70% token reduction)
├── skills/
│   └── figma-to-component/SKILL.md   Host-agent workflow + Angular version table
├── scripts/
│   ├── build-plugin.js         Builds the classic-script plugin bundle
│   └── run-python.js           Cross-platform Python finder for the FastAPI service
├── .vscode/mcp.json            MCP server registration for VS Code
└── figma-dev-workflow.drawio   Architecture diagram
```

---

## Framework and host support

The MCP protocol is host-neutral. The server does not require a specific host,
such as Claude, Cursor, or OpenCode as the client, and it does not call a model.
The host agent uses its own reasoning model when it writes files.

| Surface | Supported behavior |
|---|---|
| Angular | Version-aware templates, selectors, modules, tokens, specs |
| React | Project-aware component patterns and context |
| Vue/other TypeScript projects | MCP context tools; host decides final conventions |
| MCP hosts | Claude Code, Cursor, OpenCode, and any stdio-compatible client |

## Angular version support

| Angular version | Template syntax | Notes |
|---|---|---|
| ≤ 17 | `*ngIf`, `*ngFor`, `*ngSwitch` | Auto-detected — `@if`/`@for` flagged as P0 error |
| ≥ 18 | `@if`, `@for`, `@switch` | New control flow preferred |

The tool reads `angular.json` and `package.json` in your project to detect the version automatically.

---

## Privacy

Everything runs locally. The service makes no outbound model calls and stores no
prompts or generated code. The only network traffic is between the Figma plugin
and `localhost:8000`.

---

## Health check

```bash
curl http://localhost:8000/health
```

```json
{
  "status": "ok",
  "version": "2.3",
  "plugin_store": { "nodes": 3, "keys": ["abc123:16:13", "..."] }
}
```

---

### Clear local storage from MCP

The MCP server exposes a guarded destructive tool:

```text
clear_storage(target="plugin_store", confirm=true)
clear_storage(target="all", confirm=true)
```

Without `confirm=true`, nothing is deleted. `plugin_store` clears extracted Figma
nodes; `all` is an alias for the same store.

## Troubleshooting

| Problem | Fix |
|---|---|
| Plugin panel shows ❌ red dot | Start the AI server: `npm run start:ai` |
| Plugin store empty | Run the plugin in Figma Desktop → click **Extract Selected** |
| `@if` generated for Angular 17 project | Host should follow `scan_project` output — re-run it |
| Node not found | Open Figma Desktop, select the node, and extract it with the figma-dev plugin |
| MCP server not in VS Code/OpenCode | Install `ai-service/requirements.txt` for the interpreter used by `ai-service/run_mcp.py`, then reload the host. |
| Code graph build fails | Call `build_code_graph(projectPath)` via MCP and check the AI service logs |
