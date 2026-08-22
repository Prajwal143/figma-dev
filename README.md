# figma-dev

> Figma → production UI/code artifacts — through any MCP host or an independent CLI.

A local Figma extraction and codebase-aware automation layer. Use it from
Claude Code, Cursor, OpenCode, another MCP client, or directly from the CLI.
It can create new components, modify existing files, or return
structured file operations for a host agent to review.

---

## How it works

```
Figma Desktop
    │  plugin extracts node (PNG + CSS + variables + variants)
    ▼
figma-dev plugin  ──WebSocket──►  FastAPI server (:8000)
                                       │  stores node in .plugin_store.json
                                       ├───────────────────────────────────────────┐
                                       ▼                                           ▼
                     MCP server (mcp_server.py, stdio)          Standalone CLI (agent.py)
                          │                                          │  independent mode
                          │  any MCP host or another client       │  python agent.py [project?]
                          │  Claude, Cursor, OpenCode, etc.       │  or: figma-dev [project?]
                         ▼                                          ▼
                  Component files written to your project
```

All model calls go through your authenticated local OpenCode installation. OpenCode owns provider authentication and model routing.

---

## Features

| Feature | Detail |
|---|---|
| **Figma Desktop plugin** | Multi-select, component variants, dev-mode annotations, node browser, extraction history |
| **Standalone CLI** | `figma-dev [project?]` — full pipeline with no host-agent dependency |
| **MCP server (29 tools)** | Full Figma extraction, project context, model selection, review, and file writing |
| **Host compatibility** | Stable stdio MCP contract for Claude Code, Cursor, OpenCode, and other MCP clients |
| **Code graph** | Parses entire codebase into a graph — agents navigate to exact 3-6 files (~70% fewer tokens) |
| **OpenCode models** | Reuses OpenCode authentication and any model from `opencode models` |
| **Design analysis** | `analyze_node()` returns a compact deterministic brief from extracted Figma metadata |
| **Codebase scanning** | Detects Angular version, template syntax, selector prefix, design tokens, existing components |
| **Angular version safety** | Auto-detects Angular ≤17 → enforces `*ngIf`/`*ngFor`, never `@if`/`@for` |
| **Code review** | Flags missing imports, memory leaks, a11y gaps, SCSS depth — P0/P1/P2 severity |
| **Write to disk** | `write_component_files()` — creates the component folder and all 3 files |
| **Figma URL input** | `get_figma_data(url)` — resolves links only against nodes already extracted by the plugin |
| **RAG memory** | ChromaDB stores previously generated components as few-shot examples |
| **Storage management** | `clear_storage()` MCP tool clears extracted nodes or RAG examples with confirmation |
| **Rich prompt context** | Agent injects design tokens, existing component patterns, and project constraints into LLM prompt |
| **Dynamic targets** | Current directory, explicit file paths, task references, graph matches, and new output paths are resolved automatically |

---

## Quick start

### Prerequisites

| Tool | Version | Install |
|---|---|---|
| Node.js | ≥ 18 | https://nodejs.org |
| Python | ≥ 3.11 | https://python.org |
| Figma Desktop | latest | https://figma.com/downloads |

### 1 — Configure OpenCode

```bash
opencode models                 # list available provider/model IDs
# Authenticate/configure OpenCode separately
```

### 2 — Install dependencies

```bash
git clone <repo>
cd figma-dev
npm install
pip install -r ai-service/requirements.txt
```

### 3 — Configure environment

```bash
cp ai-service/.env.example ai-service/.env
# Edit ai-service/.env if needed — OpenCode mode reuses the models/auth configured in OpenCode
```

Key variables:

```env
OPENCODE_MODEL=github-copilot/gpt-5.6-luna # default; override per request if needed
OPENCODE_BIN=wsl.exe                    # use opencode for a native Windows install
OPENCODE_WSL_BIN=/root/.opencode/bin/opencode
OPENCODE_TIMEOUT=300
OPENCODE_AGENT=plan
```

### 4 — Build

```bash
npm run build:cli                    # builds bin/figma-dev.js
npm run build:plugin                   # bundles the Figma plugin for its runtime
npm run build:ai                     # installs Python dependencies
npm link                             # exposes the `figma-dev` command
```

Build everything and start the FastAPI service in one command:

```bash
npm start
```

`npm start` runs `npm run build` first. The build includes the CLI launcher,
classic-script Figma plugin bundle, and Python dependencies, then starts FastAPI
on port `8000`.

---

## Usage — Independent CLI

The CLI is independent of editor integrations and MCP hosts. Run it from the
target project directory or pass a project/file path.

```powershell
# Terminal 1 — keep this running
npm run start:ai

# Figma Desktop — extract a component
# Plugins → figma-dev → select component → Extract Selected

# Terminal 2 — run from the target project or pass its path
npm run agent -- C:/Workspace/platform-frontend

# With options:
npm run agent -- C:/Workspace/platform-frontend --name TaskCard
npm run agent -- C:/Workspace/platform-frontend --framework react
npm run agent -- C:/Workspace/platform-frontend --dry-run   # preview only
npm run agent -- C:/Workspace/platform-frontend --node 16:13 --name MyComp
npm run agent -- .                         # use the current project directory
npm run agent                               # also uses the current directory
npm run agent -- src/app/app.component.ts # resolve a file to its project root
```

The agent runs **8 stages autonomously**:

| Step | Action |
|---|---|
| 0 | Health-check the AI service |
| 1 | Load the latest node from the plugin store |
| 2 | Scan the project (framework, prefix, template syntax, Angular version) |
| 3 | Extract all design tokens (CSS custom properties) |
| 4 | Load a similar existing component for pattern matching |
| 5 | Generate `.ts` + `.html` + `.scss` via the LLM (with full context) |
| 6 | Local code quality check (P0/P1/P2 rules) |
| 7 | Write all files to disk |

### Dynamic target resolution

The CLI supports both new-file generation and existing-file modification:

| Input | Resolution |
|---|---|
| No project argument | Uses the caller's current directory |
| Folder argument | Uses that folder, or walks upward to the nearest project root |
| File argument | Uses the file's nearest `angular.json` or `package.json` root |
| `--files existing.ts` | Reads and allows modification of the explicit file |
| Existing path in task text | Auto-discovers and modifies the matching file |
| New artifact/task | Derives a filename from the task/class and creates it under the source folder |
| Figma node without `--name` | Derives the component name from the extracted node |
| `--name` / `--output` | Explicitly overrides the generated component name or new-file directory |

Task mode returns full file operations with `action: "modify"` or
`action: "create"`. Use `--dry-run` to inspect the diff without writing.

### 5 — Start the AI server

```bash
npm run start:ai
# FastAPI starts on http://localhost:8000
# Health check: http://localhost:8000/health
```

### 6 — Install the Figma plugin

1. Open **Figma Desktop**
2. Menu → **Plugins** → **Development** → **Import plugin from manifest…**
3. Select `figma-plugin/manifest.json`

### 7 — Connect an MCP client

The `.vscode/mcp.json` is already configured for a local stdio MCP client.
Register the same server configuration with any compatible host.

---

## Daily workflow

### Option A — Independent CLI

```
1. Open Figma Desktop → select the component → Plugins → figma-dev → Extract Selected
2. Run `figma-dev` and enter the main node ID
3. Describe the desired artifact or change in natural language
4. Review the automatically created or modified files and run your tests.
```

### Option B — Any MCP host

```
1. Open Figma Desktop → select the component → Plugins → figma-dev → Extract Selected
2. In the MCP host of your choice:

   Ask it to build, modify, or review the extracted design.

3. The host can run the MCP workflow:
    - reads the design data and normalized context
    - builds the code graph and scans design tokens
    - generates or modifies the files required by the task
   - self-reviews for pixel accuracy (P0/P1/P2)
   - writes the files to your project

4. Review the diff in VS Code, run your tests.
```

---

## MCP tools reference (29 tools)

| # | Tool | What it does |
|---|---|---|
| 0 | `list_models(refresh?)` | List model IDs available through OpenCode |
| 1 | `clear_storage(target, confirm)` | Guarded clearing of plugin-store and RAG storage |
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
| 24 | `generate_component(id, ..., model?)` | Generate a new Figma-derived component |
| 25 | `run_coding_task(task, ..., model?)` | Create or modify arbitrary project files |
| 26 | `review_design_match(id, ...)` | Compare generated code against Figma data |
| 27 | `review_code_quality(...)` | P0/P1/P2 code-quality review |
| 28 | `write_component_files(...)` | Write generated component files to disk |

For OpenCode, the project-level `opencode.json` registers the server through
`ai-service/run_mcp.py`. On a Windows/WSL setup it launches the Windows
virtualenv through `cmd.exe`; install the Python requirements into that
environment before using the MCP server.

---

## Agent CLI reference

Run `figma-dev` with no action flags to start a continuous conversational
agent session. It starts in the current project directory and accepts
natural-language instructions immediately. Attach design context whenever you
need it with `/node [id]`:

```text
PS C:\Workspace\platform-frontend> figma-dev

figma-dev › /node 861:18875
figma-dev › Build the grid header from this design
figma-dev › Add sorting support and update the existing header component
figma-dev › /status
figma-dev › /exit
```

The session is intentionally shell-portable and works in PowerShell, WSL, and
plain terminals. Both conversation and coding requests use the current project
context; an attached node is also included when available. This keeps intent
and implementation context consistent, although casual replies take the same
project-bootstrap time as other context-aware requests. Use `--no-menu` for
scripts and CI.

Session commands:

| Command | Action |
|---|---|
| `/node [number|id]` | Show saved nodes and select one by number, or provide an ID |
| `/mock` | Attach a dummy design context for local testing |
| `/model [provider/model]` | Switch the OpenCode model; blank resets to the configured default |
| `/models` | List available OpenCode model IDs |
| `/project [path]` | Change the project root |
| `/status` | Show project, node, and model |
| `/storage [target]` | Clear `plugin_store`, `rag`, or `all` after confirmation |
| `/help` | Show session commands |
| `/exit` | End the session |

```bash
# Independent CLI (project path is optional)
npm run agent -- <project_path>                   # generate from last extracted node
npm run agent -- <project_path> --name TaskCard   # override component name
npm run agent -- <project_path> --framework react # React output
npm run agent -- <project_path> --node 16:13      # use specific Figma node
npm run agent -- <project_path> --dry-run         # preview without writing
npm run agent -- <project_path> --no-menu         # direct pipeline, no menu
npm run agent -- --mock-node                      # test the conversational loop without Figma

# Or run directly:
python ai-service/agent.py <project_path> [options]

# Or use the npm CLI launcher:
figma-dev <project_path> --model <provider/model>

# From another project folder, the path is optional:
cd C:/Workspace/platform-frontend
figma-dev --model provider/model
```

---

## Project structure

```
figma-dev/
├── figma-plugin/               Figma Desktop plugin (TypeScript)
│   ├── src/code.ts             Plugin logic — extraction, multi-select, variants, annotations
│   └── ui.html                 Dark tabbed UI — Selection / Browse / History
├── ai-service/                 Python FastAPI server
│   ├── main.py                 WebSocket, /models, /storage/clear, /generate, /fix, /health
│   ├── mcp_server.py           MCP stdio server — 29 tools
│   ├── agent.py                Independent agent — full pipeline, no MCP host needed
│   ├── .env                    Configuration (copy from .env.example)
│   └── services/
│       ├── llm.py              OpenCode model execution and JSONL parsing
│       ├── rag.py              ChromaDB few-shot retrieval
│       ├── code_graph.py       Codebase graph parser (~70% token reduction)
│       ├── import_fixer.py     Angular import injection
│       └── framework_detector.py
├── skills/
│   └── figma-to-component/SKILL.md   LLM prompt + Angular version table
├── scripts/run-agent.js        Cross-platform npm CLI launcher
├── scripts/build-cli.js        Builds bin/figma-dev.js
├── bin/figma-dev.js            Generated CLI launcher
└── .vscode/mcp.json            MCP server registration for VS Code
```

---

## Framework and host support

The MCP protocol is host-neutral. The server does not require a specific host,
such as Claude,
Cursor, or OpenCode as the client. OpenCode is the model backend used by the
FastAPI generation endpoints, while MCP hosts may use their own reasoning model
when they write files directly.

| Surface | Supported behavior |
|---|---|
| Angular | Version-aware templates, selectors, modules, tokens, specs |
| React | Project-aware component generation and task mode |
| Vue/other TypeScript projects | Task mode and MCP context tools; host decides final conventions |
| MCP hosts | Claude Code, Cursor, OpenCode, and any stdio-compatible client |
| Independent mode | `figma-dev`, `npm run agent`, or `python ai-service/agent.py` |

## Angular version support

| Angular version | Template syntax | Notes |
|---|---|---|
| ≤ 17 | `*ngIf`, `*ngFor`, `*ngSwitch` | Auto-detected — `@if`/`@for` flagged as P0 error |
| ≥ 18 | `@if`, `@for`, `@switch` | New control flow preferred |

The tool reads `angular.json` and `package.json` in your project to detect the version automatically.

---

## Privacy

Generation uses the authenticated OpenCode installation. OpenCode may route requests to the provider configured in its own profile. ChromaDB remains local. Set `OPENCODE_MODEL` for a default or pass `model` to generation requests and `--model` to the standalone agent.

---

## Health check

```bash
curl http://localhost:8000/health
```

```json
{
  "status": "ok",
  "llm_provider": "opencode",
  "llm": "✅ OpenCode available",
  "model": "provider/model",
  "chromadb": true,
  "plugin_store": { "nodes": 3, "keys": ["abc123:16:13", "..."] }
}
```

---

### Clear local storage from MCP

The MCP server exposes a guarded destructive tool:

```text
clear_storage(target="plugin_store", confirm=true)
clear_storage(target="rag", confirm=true)
clear_storage(target="all", confirm=true)
```

Without `confirm=true`, nothing is deleted. `plugin_store` clears extracted Figma
nodes; `rag` clears generated-component examples; `all` clears both.

## Troubleshooting

| Problem | Fix |
|---|---|
| | Plugin panel shows ❌ red dot | Start the AI server: `npm run start:ai` |
| Plugin store empty | Run the plugin in Figma Desktop → click **Extract Selected** |
| OpenCode model unavailable | Run `opencode models` and set `OPENCODE_MODEL` to an available `provider/model` ID |
| `@if` generated for Angular 17 project | Agent auto-detects syntax — re-run with latest `scan_project` |
| Node not found | Open Figma Desktop, select the node, and extract it with the figma-dev plugin |
| MCP server not in VS Code/OpenCode | Install `ai-service/requirements.txt` for the interpreter used by `ai-service/run_mcp.py`, then reload the host. On Windows/WSL use the configured `cmd.exe` launcher in `opencode.json`. |
| Generated code is empty | Check AI service logs (`npm run start:ai`) and verify `opencode run --model <provider/model> "Reply OK"` works |
| Code graph build fails | Run `npm run agent -- <path> --dry-run` to see the error |
