#!/usr/bin/env python3
import sys, io
# Ensure UTF-8 output on Windows (box-drawing chars, arrows, etc.)
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")
"""
figma-dev independent agent — Figma-to-artifact and coding-task pipeline, no MCP host required.

Usage:
    python agent.py [project_path] [options]
    figma-dev                         # opens the continuous conversational agent

Options:
    --name NAME          Component name override (default: derived from Figma node name)
    --framework FWRK     angular | react  (default: auto-detected from package.json)
    --output DIR         Output folder relative to project root (default: auto-detected)
    --node NODE_ID       Specific node ID to use (default: most recently extracted)
    --dry-run            Print what would be written without writing files
    --no-menu            Use the direct pipeline instead of the conversational loop
    --mock-node          Use a local dummy Figma design for testing the session

Examples:
    python agent.py C:/Workspace/platform-frontend
    python agent.py C:/Workspace/platform-frontend --name TaskCard
    python agent.py C:/Workspace/platform-frontend --framework react --output src/components
    python agent.py C:/Workspace/platform-frontend --node 16:13 --dry-run
"""

import argparse
import difflib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from urllib.parse import quote
from datetime import datetime
from pathlib import Path

# ── Config ────────────────────────────────────────────────────────────────────
AI_URL     = os.environ.get("AI_SERVICE_URL", "http://127.0.0.1:8000")
STORE_PATH = Path(__file__).parent / ".plugin_store.json"

# ── Terminal helpers ──────────────────────────────────────────────────────────
def _hr():    print("\n" + "─" * 64)
def step(n, msg): _hr(); print(f"  STEP {n}  {msg}")
def ok(msg):   print(f"  ✅  {msg}")
def warn(msg): print(f"  ⚠   {msg}")
def fail(msg): print(f"  ❌  {msg}"); sys.exit(1)
def info(msg): print(f"       {msg}")
def ask(msg: str, default: str = "") -> str:
    """Prompt the user. Returns stripped input, or default if empty."""
    hint = f" [{default}]" if default else ""
    try:
        val = input(f"\n  ▶  {msg}{hint}: ").strip()
        return val if val else default
    except (EOFError, KeyboardInterrupt):
        print()
        sys.exit(0)


def _resolve_project_path(value: str = "") -> str:
    """Resolve a project folder or file relative to the caller's directory."""
    candidate = Path(value).expanduser() if value else Path.cwd()
    if not candidate.is_absolute():
        candidate = Path.cwd() / candidate
    candidate = candidate.resolve()

    if not candidate.exists():
        fail(f"Project path not found: {candidate}")

    # A component file or nested source folder should resolve to the nearest
    # Angular/Node project root rather than making the source folder the root.
    start = candidate.parent if candidate.is_file() else candidate
    for directory in (start, *start.parents):
        if (directory / "angular.json").is_file() or (directory / "package.json").is_file():
            return str(directory)

    return str(start)


# ── HTTP ──────────────────────────────────────────────────────────────────────
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

def _post(path: str, body: dict) -> dict:
    data = json.dumps(body).encode()
    req = urllib.request.Request(
        f"{AI_URL}{path}",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with _opener.open(req, timeout=180) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        body_text = e.read().decode(errors="replace")
        raise RuntimeError(f"HTTP {e.code} from {path}: {body_text}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(
            f"Cannot reach AI service at {AI_URL}. "
            "Run `npm run start:ai` in the figma-dev folder first."
        ) from e


def _get(path: str) -> dict:
    """GET a JSON response from the local FastAPI service."""
    req = urllib.request.Request(f"{AI_URL}{path}", method="GET")
    try:
        with _opener.open(req, timeout=30) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code} from {path}: {e.read().decode(errors='replace')}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(
            f"Cannot reach AI service at {AI_URL}. "
            "Run `npm run start:ai` in the figma-dev folder first."
        ) from e


def _check_service():
    try:
        with _opener.open(f"{AI_URL}/health", timeout=10) as r:
            h = json.loads(r.read())
            ok(f"AI service reachable — LLM: {h.get('llm', '?')}")
            return h
    except Exception:
        fail(
            f"AI service not running at {AI_URL}.\n"
            "       Start it first: npm run start:ai"
        )


def _resolve_session_model(value: str, current: str) -> str:
    """Validate an interactive model selection against the live catalog."""
    candidate = value.strip()
    if not candidate or candidate.lower() in {"default", "opencode default", "reset", "luna"}:
        return ""
    try:
        models = _get("/models?refresh=true").get("models", [])
    except Exception as error:
        warn(f"Could not validate model against OpenCode: {error}")
        return current
    if candidate in models:
        return candidate
    normalized = re.sub(r"[^a-z0-9]", "", candidate.lower())
    renamed = next(
        (model for model in models if re.sub(r"[^a-z0-9]", "", model.lower()) == normalized),
        "",
    )
    if renamed:
        return renamed
    warn(f"Model '{candidate}' is not available. Use /models to list valid IDs or /model to reset Luna.")
    return current


def _load_node_context(node_id: str) -> tuple[str, str, dict]:
    """Return (file_key, normalized node ID, cached node data)."""
    store = _load_store()
    result = _pick_node(store, node_id)
    if not result:
        raise RuntimeError(
            f"Figma node '{node_id}' is not in the local plugin store. "
            "Extract it in Figma Desktop first."
        )
    key, node = result
    parts = key.split(":", 1)
    file_key = parts[0] if parts else ""
    normalized_id = str(node.get("nodeId", "")) or (parts[1] if len(parts) > 1 else node_id)
    return file_key, normalized_id, node


def _mock_node_context(node_id: str) -> tuple[str, str, dict]:
    """Return a small design context for local conversational-loop testing."""
    return "mock", node_id or "mock:1", {
        "nodeId": node_id or "mock:1",
        "nodeName": "Mock Card",
        "nodeType": "FRAME",
        "designContext": {
            "id": node_id or "mock:1",
            "name": "Mock Card",
            "type": "FRAME",
            "bounds": {"x": 0, "y": 0, "width": 320, "height": 180},
            "layout": {"mode": "column", "gap": "16px", "padding": "24px"},
            "styles": {
                "fills": [{"type": "SOLID", "color": "#ffffff"}],
                "borderRadius": "12px",
            },
            "children": [
                {"id": "mock:title", "name": "Title", "type": "TEXT", "characters": "Mock card"},
                {"id": "mock:body", "name": "Body", "type": "TEXT", "characters": "Example content"},
            ],
        },
    }


def _safe_node_context(node_id: str, mock: bool = False) -> tuple[str, str, dict] | None:
    if mock:
        return _mock_node_context(node_id)
    try:
        return _load_node_context(node_id)
    except RuntimeError:
        return None


def _node_context_json(node: dict) -> str:
    """Keep the design context detailed enough for the coding model."""
    context = node.get("designContext")
    if context:
        return json.dumps(context, ensure_ascii=True)
    metadata = node.get("metadata", {})
    if isinstance(metadata, str):
        try:
            metadata = json.loads(metadata)
        except json.JSONDecodeError:
            metadata = {}
    return json.dumps({
        "nodeId": node.get("nodeId"),
        "name": node.get("nodeName"),
        "type": node.get("nodeType"),
        "metadata": metadata,
        "cssProperties": node.get("cssProperties", {}),
        "variables": node.get("variables", []),
    }, ensure_ascii=True)


def _task_context_files(project_path: str, task: str, framework: str, artifact_type: str) -> tuple[dict, list[dict]]:
    """Build the same project context used by direct task mode."""
    scan = _scan_project(project_path)
    detected = framework or scan.get("framework", "angular")
    graph_info = _analyse_code_graph(project_path, task[:80], task[:80])
    graph_paths = [item.get("path", "") for item in graph_info.get("similar_components", []) if item.get("path")][:2]
    discovered = _find_task_files(project_path, task, artifact_type, graph_paths, [])
    existing_pattern = discovered[0]["content"][:1500] if discovered else ""
    context = {
        "framework": detected,
        "selectorPrefix": scan.get("selectorPrefix", "app"),
        "templateSyntax": scan.get("templateSyntax", "legacy"),
        "constraints": scan.get("constraints", []),
        "designTokens": _get_design_tokens(project_path),
        "existingPattern": existing_pattern,
        "projectPath": project_path,
    }
    return context, discovered


def _apply_task_operations(files: list[dict], project_path: str, output_dir: str = "") -> list[str]:
    """Resolve and write model-selected create/modify operations."""
    known_files: dict[str, Path] = {}
    for file_op in files:
        rel = str(file_op.get("path", ""))
        path = Path(rel)
        if rel:
            known_files[rel] = Path(project_path) / rel
            known_files[path.name] = Path(project_path) / rel
    write_map: dict[str, str] = {}
    for file_op in files:
        content = file_op.get("content", "")
        if not content.strip():
            continue
        rel = file_op.get("path", "generated.ts")
        action = file_op.get("action", "create")
        resolved = _resolve_write_path(rel, action, project_path, output_dir, known_files)
        write_map[str(resolved)] = content
    return _do_write(write_map)


def _detect_task_artifact_type(task: str) -> str:
    """Infer a broad task type for project-context discovery."""
    value = task.lower()
    for artifact, keywords in {
        "service": ("service", "api", "http", "fetch"),
        "guard": ("guard", "auth", "permission", "role"),
        "pipe": ("pipe", "format", "transform"),
        "directive": ("directive",),
        "module": ("module", "routing"),
        "store": ("store", "state", "mobx"),
        "component": ("component", "page", "view", "widget", "card", "dialog"),
        "modify": ("add", "update", "modify", "change", "fix", "edit"),
    }.items():
        if any(keyword in value for keyword in keywords):
            return artifact
    return "any"


def _chat_request_payload(
    message: str,
    project: str,
    conversation: list[str],
    node_context: tuple[str, str, dict] | None,
    model: str,
) -> dict:
    """Build a chat request with the same project/design context as the session."""
    return {
        "message": message,
        "projectPath": project,
        "conversation": conversation[-8:],
        "figmaContext": _node_context_json(node_context[2]) if node_context else "",
        "useProjectContext": True,
        "model": model,
    }


def _interactive_agent_loop(project: str, model: str, node_id: str, mock_node: bool = False) -> None:
    """Run a continuous conversational loop instead of a numbered menu."""
    conversation: list[str] = []
    print("\n  figma-dev is ready. Describe what you want built or changed.")
    print("  The selected design is used when attached; otherwise I can still chat or code.")
    print("  Commands: /node [number|id], /mock, /model [id], /models, /project [path], /status, /help, /exit\n")
    while True:
        try:
            request = input("figma-dev › ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not request:
            continue
        if request in {"/exit", "/quit", "q"}:
            return
        if request == "/help":
            print("  Describe an implementation or change in natural language.")
            print("  /node [n|id]   list saved nodes or select the main Figma design node")
            print("  /mock          attach a dummy design for local testing")
            print("  /model [id]    switch OpenCode model; blank resets to default")
            print("  /models        list available OpenCode models")
            print("  /project [p]   switch project root")
            print("  /status        show current project, node, and model")
            print("  /storage [t]   clear plugin_store, rag, or all")
            print("  /exit          leave the session")
            continue
        if request.startswith("/node"):
            value = request[5:].strip()
            value = value or _prompt_main_node_id()
            if _safe_node_context(value):
                node_id = value
                mock_node = False
                ok(f"Main Figma node: {node_id}")
            else:
                node_id = value
                mock_node = False
                warn(f"I can't find '{value}' in the local Figma store yet. Conversation mode is still available; extract the node and use /node again when ready.")
            continue
        if request == "/mock":
            mock_node = True
            node_id = "mock:1"
            ok("Mock design attached for testing")
            continue
        if request == "/models":
            try:
                models = _get("/models?refresh=true").get("models", [])
                print("  Available OpenCode models:")
                for available in models:
                    print(f"    {available}")
            except Exception as error:
                warn(f"Could not load OpenCode models: {error}")
            continue
        if request.startswith("/model"):
            value = request[6:].strip()
            selected = _resolve_session_model(value, model)
            if selected != model or not value:
                model = selected
                ok(f"Model: {model or 'default'}")
            continue
        if request.startswith("/project"):
            value = request[8:].strip()
            if value:
                project = _resolve_project_path(value)
                ok(f"Project: {project}")
            else:
                project = _menu_project(project)
            continue
        if request == "/status":
            print(f"  Project: {project}\n  Node:    {node_id or 'not selected'}\n  Model:   {model or 'default'}")
            continue
        if request.startswith("/storage"):
            parts = request.split(maxsplit=1)
            target = parts[1].strip() if len(parts) > 1 else ""
            if target not in {"plugin_store", "rag", "all"}:
                warn("Usage: /storage plugin_store|rag|all")
                continue
            confirmation = ask(f"Type CLEAR to delete {target}")
            if confirmation == "CLEAR":
                try:
                    result = _post("/storage/clear", {"target": target, "confirm": True})
                    ok(f"Storage cleared: {json.dumps(result.get('cleared', {}))}")
                except Exception as error:
                    warn(f"Storage clear failed: {error}")
            else:
                warn("Cancelled. Nothing was deleted.")
            continue

        try:
            node_context = _safe_node_context(node_id, mock_node)
            implementation_hint = any(word in request.lower() for word in (
                "build", "create", "add", "update", "modify", "change", "fix", "implement", "write", "generate",
            ))
            if not node_context and not implementation_hint:
                response = _post(
                    "/chat",
                    _chat_request_payload(request, project, conversation, node_context, model),
                ).get("message", "")
                print(f"\n  {response}\n")
                conversation.append(request)
                continue
            if not node_context:
                node_context = ("", "", {"designContext": ""})
            file_key, normalized_id, node = node_context
            artifact_type = _detect_task_artifact_type(request)
            context, discovered = _task_context_files(project, request, "", artifact_type)
            context.update({
                "figmaNodeId": normalized_id,
                "figmaFileKey": file_key,
                "figmaContext": _node_context_json(node) if node.get("designContext") else "",
                "conversation": conversation[-6:],
            })
            files = _post("/task", {
                "task": request,
                "projectPath": project,
                "framework": context["framework"],
                "artifactType": artifact_type,
                "selectorPrefix": context["selectorPrefix"],
                "templateSyntax": context["templateSyntax"],
                "designTokens": context["designTokens"],
                "constraints": context["constraints"],
                "existingPattern": context["existingPattern"],
                "existingFiles": [{"path": f["path"], "content": f["content"], "action": "modify"} for f in discovered],
                "figmaNodeId": normalized_id,
                "figmaFileKey": file_key,
                "figmaContext": context["figmaContext"],
                "conversation": conversation[-6:],
                "model": model,
            }).get("files", [])
            operations = ", ".join(f"{f.get('action', 'create')} {f.get('path', '?')}" for f in files)
            info(f"Model plan: {operations}")
            written = _apply_task_operations(files, project)
            for path in written:
                ok(f"Written: {_rel(path, project)}")
            conversation.append(request)
            print("  Ready for the next instruction.\n")
        except Exception as error:
            warn(f"Request failed: {error}")


def _prompt_main_node_id() -> str:
    """Show saved Figma nodes and let the user choose one by number or ID."""
    try:
        remote_store = _get("/nodes")
    except Exception as error:
        warn(f"Could not load plugin nodes: {error}")
        remote_store = {}

    if remote_store:
        entries = list(remote_store.items())[-30:]
        print("Saved Figma nodes:")
        for index, (key, node) in enumerate(entries, start=1):
            node_id = node.get("nodeId") or key.split(":", 1)[-1]
            label = node.get("nodeName") or node.get("name", "?")
            node_type = node.get("nodeType", "?")
            width = node.get("width")
            height = node.get("height")
            size = f"{width:g}x{height:g}px" if isinstance(width, (int, float)) and isinstance(height, (int, float)) else "size unknown"
            print(f"  {index:>2}. {label} ({node_type}) — {node_id} — {size}")
        print()

        selection = ask("Choose a saved node number, paste an ID, or press Enter to continue without design").strip()
        if not selection:
            return ""
        if selection.isdigit():
            index = int(selection) - 1
            if 0 <= index < len(entries):
                key, node = entries[index]
                return str(node.get("nodeId") or key.split(":", 1)[-1])
            warn("That node number is not in the list. Continuing without a design node.")
            return ""
        return selection

    return ask("No saved Figma nodes. Paste an ID, or press Enter to continue without design").strip()


def _menu_project(project: str) -> str:
    candidate = ask("Project folder or file", default=project)
    try:
        return _resolve_project_path(candidate)
    except SystemExit:
        input("\n  Press Enter to return…")
        return project


# ── Figma URL parser ──────────────────────────────────────────────────────────
def _parse_figma_url(url: str) -> tuple[str, str] | None:
    """Extract (file_key, node_id) from a Figma URL. Returns None if not a valid Figma URL."""
    fk = re.search(r"figma\.com/(?:file|design)/([A-Za-z0-9_-]+)", url)
    if not fk:
        return None
    file_key = fk.group(1)
    nid = re.search(r"[?&]node-id=([^&]+)", url) or re.search(r"#([0-9]+:[0-9]+)", url)
    if not nid:
        return None
    node_id = nid.group(1).replace("%3A", ":").replace("%2F", "/")
    return file_key, node_id


# ── Plugin store ──────────────────────────────────────────────────────────────
def _load_store() -> dict:
    if STORE_PATH.exists():
        try:
            return json.loads(STORE_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def _normalise_id(node_id: str) -> str:
    return node_id.replace("-", ":").lower()


def _pick_node(store: dict, node_id: str = "") -> tuple[str, dict] | None:
    """Return (store_key, node_data) — latest node if node_id not specified."""
    if not store:
        return None
    if node_id:
        nm = _normalise_id(node_id)
        for k, v in store.items():
            if k.split(":", 1)[-1].lower() == nm:
                return k, v
            if _normalise_id(str(v.get("nodeId", ""))) == nm:
                return k, v
        return None
    # Most recently added = last key (insertion order preserved in Python 3.7+)
    key = list(store.keys())[-1]
    return key, store[key]


# ── Project scanning ──────────────────────────────────────────────────────────
def _scan_project(project_path: str) -> dict:
    """Lightweight project scan — returns framework, prefix, templateSyntax, constraints."""
    root = Path(project_path)
    result = {
        "framework": "angular",
        "selectorPrefix": "app",
        "templateSyntax": "legacy",
        "constraints": [],
        "keyDependencies": [],
        "componentsDir": "",
    }

    pkg = root / "package.json"
    if pkg.exists():
        try:
            pkg_data = json.loads(pkg.read_text(encoding="utf-8"))
            deps = {**pkg_data.get("dependencies", {}), **pkg_data.get("devDependencies", {})}
            if "react" in deps:
                result["framework"] = "react"
            elif "@angular/core" in deps:
                result["framework"] = "angular"
                ver = deps["@angular/core"].lstrip("^~")
                try:
                    major = int(ver.split(".")[0])
                except Exception:
                    major = 0
                if major < 17:
                    result["templateSyntax"] = "legacy"
                    result["constraints"].append(f"Angular {major}: use *ngIf/*ngFor only.")

            if "@toppanmerrill/tm-ui" in deps:
                result["constraints"].append("Prefer @toppanmerrill/tm-ui components over raw HTML.")
            if "@jsverse/transloco" in deps or "@ngneat/transloco" in deps:
                result["constraints"].append("Use | transloco pipe for all visible text strings.")
            if "mobx-angular" in deps:
                result["constraints"].append("State management: MobX — do not add BehaviorSubject/NgRx.")
        except Exception:
            pass

    aj = root / "angular.json"
    if aj.exists():
        try:
            aj_data = json.loads(aj.read_text(encoding="utf-8"))
            for pval in aj_data.get("projects", {}).values():
                prefix = pval.get("prefix", "app")
                result["selectorPrefix"] = prefix
                result["constraints"].append(f"Selector prefix: '{prefix}-'.")
                break
        except Exception:
            pass

    # Detect template syntax from existing HTML files
    src = root / "src"
    if src.exists():
        new_count = old_count = 0
        for f in list(src.rglob("*.component.html"))[:30]:
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
                if "@if(" in text or "@for(" in text:
                    new_count += 1
                if "*ngIf" in text or "*ngFor" in text:
                    old_count += 1
            except Exception:
                pass
        if new_count > old_count:
            result["templateSyntax"] = "control-flow"
            result["constraints"].append("Use @if/@for — project uses new Angular control flow syntax.")
        else:
            result["templateSyntax"] = "legacy"
            result["constraints"].append("Use *ngIf/*ngFor — project uses legacy structural directives. Do NOT use @if/@for.")

        # Find components folder (framework-aware)
        if result.get("framework") == "react":
            dir_candidates = ("src/components", "src/features", "src/ui",
                              "src/app/components", "src")
        else:
            dir_candidates = ("src/app/components", "src/app/shared/components",
                              "src/app/shared", "src/app")
        for candidate in dir_candidates:
            if (root / candidate).exists():
                result["componentsDir"] = str(root / candidate)
                break

    return result


def _get_design_tokens(project_path: str) -> str:
    """Return a string summary of CSS custom properties found in the project."""
    root = Path(project_path)
    src = root / "src"
    if not src.exists():
        return ""

    all_tokens: list[str] = []
    candidates = (
        list(src.rglob("_variables.scss")) +
        list(src.rglob("_tokens.scss")) +
        list(src.rglob("_theme.scss")) +
        list(src.rglob("variables.scss")) +
        list(src.glob("styles.scss")) +
        list(src.glob("styles.css"))
    )
    for f in candidates[:8]:
        try:
            content = f.read_text(encoding="utf-8", errors="replace")
            found = re.findall(r"--([\w-]+)\s*:\s*([^;]+);", content)
            all_tokens.extend(f"--{n}: {v.strip()}" for n, v in found)
        except Exception:
            pass

    if not all_tokens:
        for f in list(src.rglob("*.scss"))[:5]:
            try:
                content = f.read_text(encoding="utf-8", errors="replace")
                found = re.findall(r"--([\w-]+)\s*:\s*([^;]+);", content)
                all_tokens.extend(f"--{n}: {v.strip()}" for n, v in found[:40])
            except Exception:
                pass

    return "\n".join(all_tokens[:120])  # cap to avoid token overflow


def _get_existing_component(project_path: str, keyword: str) -> str:
    """Read the first component matching keyword — return concatenated source."""
    root = Path(project_path)
    src = root / "src"
    if not src.exists():
        return ""

    needle = keyword.lower().replace(" ", "-")
    matches = list(src.rglob(f"*{needle}*.component.ts"))
    if not matches:
        matches = [p for p in src.rglob("*.component.ts") if needle in p.stem.lower()]
    if not matches:
        # Fall back to any component for pattern reference
        matches = list(src.rglob("*.component.ts"))[:1]
    if not matches:
        return ""

    base = matches[0]
    out_parts = []
    for suffix in (".component.ts", ".component.html", ".component.scss"):
        candidate = Path(str(base).replace(".component.ts", suffix))
        if candidate.exists():
            try:
                content = candidate.read_text(encoding="utf-8", errors="replace")[:3000]
                out_parts.append(f"### {candidate.name}\n```\n{content}\n```")
            except Exception:
                pass
    return "\n\n".join(out_parts)


# ── Path resolution for modify/create ───────────────────────────────────────
def _resolve_write_path(
    rel_path: str,
    action: str,
    project_path: str,
    output_dir: str,
    known_files: dict[str, Path],
    framework: str = "angular",
) -> Path:
    """
    Resolve LLM-returned path to an absolute filesystem path.

    Priority for 'modify':
      1. Exact match against known_files (files we read as context)
      2. Search project for a file with the same name
      3. Fall through to create logic

    Priority for 'create':
      1. output_dir / rel_path  (if output_dir specified)
      2. project_path / rel_path  (if rel_path starts with src/)
      3. project_path / src/app/ or src/ basename  (fallback, framework-aware)
    """
    root = Path(project_path)
    # Normalise: LLM may return Windows backslashes or mixed separators
    rel_path_norm = rel_path.replace("\\", "/")
    fname = Path(rel_path_norm).name

    if action == "modify":
        # 1. Exact key match (stored with forward slashes)
        if rel_path_norm in known_files:
            return known_files[rel_path_norm]
        # 2. Original key (in case stored differently)
        if rel_path in known_files:
            return known_files[rel_path]
        # 3. Filename-only match
        if fname in known_files:
            return known_files[fname]
        # 4. Search project filesystem by filename
        src = root / "src"
        if src.exists():
            matches = sorted(src.rglob(f"**/{fname}"))
            if matches:
                return matches[0]
        # 5. Fall through — construct from relative path
        return root / rel_path_norm

    # action == "create"
    if Path(rel_path_norm).is_absolute():
        return Path(rel_path_norm)
    if output_dir:
        return Path(output_dir) / rel_path_norm
    # Use path as-is relative to project root when it starts with src/
    if rel_path_norm.startswith("src/"):
        return root / rel_path_norm
    # Place new files in framework-appropriate default dir
    default_sub = "src/app" if framework == "angular" else "src"
    return root / default_sub / rel_path_norm


# ── Name helpers ──────────────────────────────────────────────────────────────
def _to_pascal(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]", " ", name).title().replace(" ", "")


def _to_kebab(pascal: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "-", pascal).lower()


# ── Code quality checker (local, no LLM) ─────────────────────────────────────
def _check_quality(ts: str, html: str, scss: str, scan: dict) -> list[str]:
    issues = []
    prefix = scan.get("selectorPrefix", "app")
    syntax = scan.get("templateSyntax", "legacy")

    sel = re.search(r"selector\s*:\s*['\"]([^'\"]+)['\"]", ts)
    if sel and not sel.group(1).startswith(prefix):
        issues.append(f"[P0] Selector '{sel.group(1)}' must start with '{prefix}-'.")

    if syntax == "legacy":
        if re.search(r"^\s*@if\s*\(", html, re.MULTILINE) or re.search(r"^\s*@for\s*\(", html, re.MULTILINE):
            issues.append("[P0] @if/@for used but project requires *ngIf/*ngFor.")
    else:
        if "*ngIf" in html or "*ngFor" in html:
            issues.append("[P0] *ngIf/*ngFor used but project requires @if/@for.")

    if "ChangeDetectionStrategy.OnPush" not in ts:
        issues.append("[P1] Missing ChangeDetectionStrategy.OnPush.")

    if "*ngIf" in html and "NgIf" not in ts and "CommonModule" not in ts:
        issues.append("[P0] *ngIf used but NgIf/CommonModule not imported.")
    if "*ngFor" in html and "NgFor" not in ts and "CommonModule" not in ts:
        issues.append("[P0] *ngFor used but NgFor/CommonModule not imported.")
    if "@if" in html and "CommonModule" not in ts and "NgIf" not in ts:
        pass  # @if is built-in, no import needed
    if "subscribe(" in ts and "takeUntil" not in ts and "takeUntilDestroyed" not in ts and "ngOnDestroy" not in ts:
        issues.append("[P1] Observable subscribed without takeUntilDestroyed — memory leak.")
    if "console.log" in ts:
        issues.append("[P2] console.log found — remove before committing.")
    if "any;" in ts or ": any" in ts:
        issues.append("[P2] Avoid 'any' type — define proper interfaces.")
    if "TODO" in ts or "TODO" in html or "FIXME" in ts:
        issues.append("[P1] TODO/FIXME placeholder found — must be resolved.")
    if re.search(r"<(div|span)[^>]*\(click\)", html) and 'role=' not in html:
        issues.append("[P1] Clickable div/span without role='button' — accessibility issue.")

    imgs = re.findall(r"<img(?![^>]*alt=)", html)
    if imgs:
        issues.append(f"[P1] {len(imgs)} <img> tag(s) missing alt attribute.")

    # Check for empty template/styles
    if not html.strip():
        issues.append("[P0] Empty HTML template generated.")
    if not scss.strip():
        issues.append("[P2] Empty SCSS file — styles may be missing.")
    if len(ts) < 200:
        issues.append("[P0] TypeScript file suspiciously short — likely incomplete.")

    return issues


# ── Spec file generator ───────────────────────────────────────────────────────
def _generate_spec(component_name: str, kebab: str, ts: str, html: str, scan: dict, framework: str = "angular", model: str = "") -> str:
    """Generate a unit test spec — LLM via /spec endpoint first, local template as fallback."""
    try:
        result = _post("/spec", {
            "ts": ts,
            "html": html,
            "componentName": component_name,
            "framework": framework,
            "model": model,
        })
        spec = result.get("spec", "")
        if spec and len(spec) > 100:
            return spec
    except Exception:
        pass  # fall through to template

    # Local template fallback — template-aware
    prefix = scan.get("selectorPrefix", "app")
    selector = f"{prefix}-{kebab}"
    inputs = re.findall(r"@Input\(\)\s+\w+\s+(\w+)", ts)
    input_block = "\n".join(
        f"    component.{i} = undefined as any; // TODO: set test value" for i in inputs
    )

    # Detect pure ng-content projection component
    html_stripped = html.strip()
    is_projection = bool(re.fullmatch(
        r'<ng-content[^/]*/?>|<ng-content>\s*</ng-content>', html_stripped
    ))

    if is_projection:
        projection_test = f"""
  it('should project content into the host', () => {{
    const el: HTMLElement = fixture.nativeElement;
    el.innerHTML = '<span class="projected">hello</span>';
    fixture.detectChanges();
    expect(el.textContent).toContain('hello');
  }});"""
    else:
        # Extract tag names actually used in the template
        tags = re.findall(r'<([a-z][\w-]+)', html)
        unique_tags = list(dict.fromkeys(t for t in tags if '-' in t or t not in
            ('div','span','p','h1','h2','h3','h4','h5','h6','ul','li','a','button',
             'input','form','label','section','article','header','footer','main','nav')))
        tag_test = ""
        if unique_tags:
            tag_test = f"""
  it('should render expected child elements', () => {{
    const el: HTMLElement = fixture.nativeElement;
    {chr(10) + '    '.join(f"expect(el.querySelector('{t}')).toBeTruthy(); // used in template" for t in unique_tags[:3])}
  }});"""
        projection_test = tag_test

    return f"""import {{ ComponentFixture, TestBed }} from '@angular/core/testing';
import {{ {component_name}Component }} from './{kebab}.component';

describe('{component_name}Component', () => {{
  let component: {component_name}Component;
  let fixture: ComponentFixture<{component_name}Component>;

  beforeEach(async () => {{
    await TestBed.configureTestingModule({{
      imports: [{component_name}Component],
    }}).compileComponents();

    fixture = TestBed.createComponent({component_name}Component);
    component = fixture.componentInstance;
{input_block}
    fixture.detectChanges();
  }});

  it('should create', () => {{
    expect(component).toBeTruthy();
  }});
{projection_test}
}});
"""


# ── Module registration finder ────────────────────────────────────────────────
def _find_nearest_module(project_path: str, comp_dir: str) -> str:
    """Walk up from comp_dir to find the nearest *.module.ts file."""
    root = Path(project_path)
    search = Path(comp_dir)
    while search != root and search != search.parent:
        modules = list(search.glob("*.module.ts"))
        if modules:
            return str(modules[0])
        search = search.parent
    return ""


# ── Code graph analysis ───────────────────────────────────────────────────────
def _analyse_code_graph(project_path: str, component_name: str, kebab: str) -> dict:
    """
    Build (or load) the project code graph via the AI service and return
    a compact summary: similar components found, their paths, modules, usages.
    Falls back to empty dict on any error (non-blocking).
    """
    result: dict = {
        "similar_components": [],   # list of {selector, path, module, inputs, usedIn}
        "target_module": "",        # nearest NgModule for the new component
        "stats": {},
        "skipped": False,
    }
    try:
        # 1. Build / refresh graph
        build_resp = _post("/code-graph/build", {
            "projectPath": project_path,
            "rebuild": False,
        })
        result["stats"] = build_resp.get("stats", {})

        # 2. Query by component name keyword
        query_resp = _post("/code-graph/query", {
            "projectPath": project_path,
            "query": kebab,
        })
        matches = query_resp.get("matches", {})
        components = matches.get("components", {})

        # Collect top-3 similar components (sorted by relevance, already ordered)
        similar: list[dict] = []
        for sel, comp_info in list(components.items())[:3]:
            similar.append({
                "selector": sel,
                "path": comp_info.get("path", ""),
                "module": comp_info.get("module", ""),
                "inputs": comp_info.get("inputs", []),
                "usedIn": comp_info.get("usedIn", [])[:3],
            })
        result["similar_components"] = similar

        # 3. Find the module the new component should belong to
        #    Use the module of the top match, or the first module in the graph
        if similar and similar[0].get("module"):
            result["target_module"] = similar[0]["module"]
        else:
            # Fall back: query for a root or shared module
            mod_resp = _post("/code-graph/query", {
                "projectPath": project_path,
                "query": "shared app",
            })
            mods = mod_resp.get("matches", {}).get("modules", {})
            if mods:
                first_mod = next(iter(mods.values()))
                result["target_module"] = first_mod.get("path", "")

    except Exception as e:
        result["skipped"] = True
        result["error"] = str(e)

    return result


# ── ANSI colour helpers ───────────────────────────────────────────────────────
_C = {
    "reset":  "\x1b[0m", "bold":  "\x1b[1m", "dim":    "\x1b[2m",
    "green":  "\x1b[32m", "red":  "\x1b[31m", "cyan":  "\x1b[36m",
    "yellow": "\x1b[33m", "gray": "\x1b[90m",
}

def _color(*codes_then_text) -> str:
    """_color("bold","green", "hello") → bold-green hello + reset."""
    *codes, text = codes_then_text
    return "".join(_C[c] for c in codes) + str(text) + _C["reset"]

def _rel(abs_path: str, project_path: str) -> str:
    try:
        return str(Path(abs_path).relative_to(Path(project_path))).replace("\\", "/")
    except ValueError:
        return abs_path


# ── Diff helpers ──────────────────────────────────────────────────────────────
def _render_diff(old_text: str, new_text: str, label: str) -> None:
    old_lines = old_text.splitlines(keepends=True)
    new_lines = new_text.splitlines(keepends=True)
    print(_color("bold", "cyan", f"  ── {label}"))
    for line in difflib.unified_diff(old_lines, new_lines, lineterm="", n=2):
        if line.startswith("+++") or line.startswith("---"):
            print(_color("dim", line))
        elif line.startswith("+"):
            print(_color("green", line))
        elif line.startswith("-"):
            print(_color("red", line))
        elif line.startswith("@@"):
            print(_color("cyan", line))
        else:
            print(_color("dim", line))


def _render_new_file(content: str, label: str) -> None:
    print(_color("bold", "green", f"  ── {label}  [new]"))
    for line in content.splitlines()[:60]:
        print(_color("green", f"+ {line}"))
    extra = content.count("\n") - 60
    if extra > 0:
        print(_color("dim", f"  … +{extra} more lines"))


# ── Diff-and-confirm ──────────────────────────────────────────────────────────
def _show_diff_and_confirm(
    write_map: dict[str, str],   # {abs_path: content}
    project_path: str,
    interactive: bool,           # False → auto-accept (CI)
    dry_run: bool = False,
) -> bool:
    """Print diff for every file. Returns True to write, False to abort."""
    any_diff = False
    for abs_path, content in write_map.items():
        if not content or not content.strip():
            continue
        label = _rel(abs_path, project_path)
        p = Path(abs_path)
        if p.exists():
            existing = p.read_text(encoding="utf-8", errors="replace")
            if existing == content:
                print(_color("dim", f"  {label} — unchanged"))
                continue
            any_diff = True
            _render_diff(existing, content, label)
        else:
            any_diff = True
            _render_new_file(content, label)
        print()

    if not any_diff:
        ok("All files unchanged")
        return True

    if dry_run:
        print(_color("yellow", "  DRY RUN — no files written."))
        return False

    if not interactive:
        return True  # CI: auto-accept

    try:
        ans = input(f"\n  {_color('bold', '[K] Keep   [U] Undo')}  › ").strip().lower()
        return ans != "u"
    except (EOFError, KeyboardInterrupt):
        print()
        return False


# ── File map builders ─────────────────────────────────────────────────────────
def _prepare_write_map(
    output_dir: str, kebab: str,
    ts: str, html: str, scss: str, spec: str,
    framework: str,
) -> dict[str, str]:
    """Return {abs_path: content} for all component files, without writing."""
    comp_dir = Path(output_dir) / kebab
    pascal = _to_pascal(kebab)
    if framework == "angular":
        return {
            str(comp_dir / f"{kebab}.component.ts"):      ts,
            str(comp_dir / f"{kebab}.component.html"):    html,
            str(comp_dir / f"{kebab}.component.scss"):    scss,
            str(comp_dir / f"{kebab}.component.spec.ts"): spec,
        }
    return {
        str(comp_dir / f"{pascal}.tsx"):         ts,
        str(comp_dir / f"{pascal}.module.scss"): scss,
        str(comp_dir / f"{pascal}.test.tsx"):    spec,
    }


def _do_write(write_map: dict[str, str]) -> list[str]:
    """Write all non-empty files in write_map. Returns list of written paths."""
    written = []
    for abs_path, content in write_map.items():
        if content and content.strip():
            Path(abs_path).parent.mkdir(parents=True, exist_ok=True)
            Path(abs_path).write_text(content, encoding="utf-8")
            written.append(abs_path)
    return written


# ── TypeScript check + LLM fix loop ──────────────────────────────────────────
def _tsc_fix_loop(project_path: str, written_files: list[str],
                  framework: str, model: str = "", max_retries: int = 3) -> None:
    """
    Run `npx tsc --noEmit --skipLibCheck` in project_path.
    If errors reference our written files, send to /fix and re-check.
    Silently skips if npx/tsc is not available.
    """
    ts_files   = [f for f in written_files if f.endswith((".component.ts", ".tsx"))
                  and not f.endswith(".spec.ts")]
    html_files = [f for f in written_files if f.endswith(".component.html")]
    scss_files = [f for f in written_files if f.endswith((".component.scss", ".module.scss"))]

    if not ts_files:
        return

    rel_written = [
        str(Path(f).relative_to(Path(project_path))).replace("\\", "/")
        for f in written_files
    ]

    for attempt in range(1, max_retries + 1):
        print(f"  {_color('dim', f'Type check ({attempt}/{max_retries})…')}", end="\r", flush=True)
        try:
            result = subprocess.run(
                ["npx", "tsc", "--noEmit", "--skipLibCheck"],
                cwd=project_path, capture_output=True, text=True, timeout=60,
            )
        except FileNotFoundError:
            print()
            warn("npx not found — skipping TypeScript check")
            return
        except subprocess.TimeoutExpired:
            print()
            warn("tsc timed out — skipping")
            return

        output = (result.stdout + result.stderr).strip()
        if not output:
            print()
            ok("No TypeScript errors")
            return

        # Keep only lines referencing our files (or bare "error TS…")
        error_lines = [
            ln for ln in output.splitlines()
            if any(rel in ln.replace("\\", "/") for rel in rel_written)
            or ln.strip().startswith("error TS")
        ]
        if not error_lines:
            print()
            ok("No TypeScript errors in generated files")
            return

        print()
        warn(f"TypeScript errors (attempt {attempt}/{max_retries}):")
        for ln in error_lines[:10]:
            info(_color("red", ln))
        if len(error_lines) > 10:
            info(f"  … and {len(error_lines) - 10} more")

        if attempt == max_retries:
            warn("Max retries reached — leaving files as-is")
            return

        ts_src   = Path(ts_files[0]).read_text(encoding="utf-8")   if ts_files   else ""
        html_src = Path(html_files[0]).read_text(encoding="utf-8") if html_files else ""
        scss_src = Path(scss_files[0]).read_text(encoding="utf-8") if scss_files else ""

        info("Sending to LLM for fixing…")
        try:
            fixed = _post("/fix", {
                "ts": ts_src, "html": html_src, "scss": scss_src,
                "errors": "\n".join(error_lines), "framework": framework,
                "projectPath": project_path,
                "model": model,
            })
            if fixed.get("code")     and ts_files:   Path(ts_files[0]).write_text(fixed["code"],     encoding="utf-8")
            if fixed.get("template") and html_files: Path(html_files[0]).write_text(fixed["template"],encoding="utf-8")
            if fixed.get("styles")   and scss_files: Path(scss_files[0]).write_text(fixed["styles"],  encoding="utf-8")
            ok("Fixed — re-checking…")
        except Exception as e:
            warn(f"Fix request failed: {e} — skipping")
            return


# ── File writer ───────────────────────────────────────────────────────────────
def _write_files(output_dir: str, kebab: str, ts: str, html: str, scss: str,
                 spec: str, framework: str, dry_run: bool) -> list[str]:
    """Legacy helper — used by callers that don't need the new diff/confirm flow."""
    write_map = _prepare_write_map(output_dir, kebab, ts, html, scss, spec, framework)
    if dry_run:
        return list(write_map.keys())
    return _do_write(write_map)


# ── Main pipeline ─────────────────────────────────────────────────────────────
def run(project_path: str, component_name: str = "", framework: str = "",
        output_dir: str = "", node_id: str = "", dry_run: bool = False,
        figma_url: str = "", interactive: bool = True, model: str = ""):

    # ── Load Figma node (plugin store or URL) ───────────────────────────
    step(1, "Load Figma node")
    store = _load_store()
    result = _pick_node(store, node_id)
    used_url_file_key = ""

    if not result and figma_url:
        parsed = _parse_figma_url(figma_url)
        if parsed:
            used_url_file_key, nid_from_url = parsed
            result = _pick_node(store, nid_from_url)
            if not result:
                warn("Node is not in the local plugin store — extract it in Figma Desktop first")
        else:
            warn("Could not parse Figma URL — check the link format")

    if not result:
        fail(
            "No Figma node found.\n"
            "       A) Extract in Figma Desktop → Plugins → figma-dev → Extract Selected\n"
            "       B) Provide a Figma URL when prompted"
        )
    key, node_data = result
    node_name = node_data.get("nodeName") or node_data.get("name", "Unknown")
    node_type = node_data.get("nodeType", "?")
    meta_raw = node_data.get("metadata", "{}")
    if isinstance(meta_raw, str):
        try:
            meta_obj = json.loads(meta_raw)
        except Exception:
            meta_obj = {}
    else:
        meta_obj = meta_raw
    ok(f"Node: '{node_name}' ({node_type})  [{meta_obj.get('width','?')}×{meta_obj.get('height','?')}px]")
    ok(f"Key:  {key}")

    # Derive component name from Figma node name if not provided
    if not component_name:
        component_name = _to_pascal(node_name)
        info(f"Component name: {component_name} (from Figma node)")

    kebab = _to_kebab(component_name)

    # ── Scan project ──────────────────────────────────────────────────────────
    step(2, f"Scan project: {project_path}")
    scan = _scan_project(project_path)
    detected_fw = scan["framework"]
    if framework:
        detected_fw = framework
    ok(f"Framework: {detected_fw}  prefix: {scan['selectorPrefix']}-  syntax: {scan['templateSyntax']}")
    for c in scan["constraints"]:
        info(c)

    # ── Design tokens ─────────────────────────────────────────────────────────
    step(3, "Extract design tokens")
    tokens_str = _get_design_tokens(project_path)
    if tokens_str:
        token_count = tokens_str.count("\n") + 1
        ok(f"Found {token_count} CSS custom properties")
    else:
        warn("No CSS custom properties found — LLM will use Figma values directly")

    # ── Code graph analysis ───────────────────────────────────────────────────
    step(4, "Analyse code graph")
    graph_info = _analyse_code_graph(project_path, component_name, kebab)
    if graph_info.get("skipped"):
        warn(f"Code graph unavailable: {graph_info.get('error', 'unknown')} — skipping")
        graph_module = ""
    else:
        stats = graph_info.get("stats", {})
        ok(f"Graph indexed: {stats.get('components', 0)} components  "
           f"{stats.get('modules', 0)} modules  {stats.get('services', 0)} services")
        similar = graph_info.get("similar_components", [])
        if similar:
            info(f"Similar components found ({len(similar)}):")
            for sc in similar:
                info(f"  {sc['selector']}  →  {sc['path']}")
                if sc.get("usedIn"):
                    info(f"    used in: {', '.join(sc['usedIn'][:2])}")
        else:
            info("No similar components found in graph")
        graph_module = graph_info.get("target_module", "")
        if graph_module:
            info(f"Suggested NgModule: {graph_module}")

    # ── Existing component pattern ─────────────────────────────────────────────
    step(5, "Load similar component for pattern matching")
    # Prefer the top graph match as pattern reference source
    graph_similar = graph_info.get("similar_components", []) if not graph_info.get("skipped") else []
    if graph_similar:
        existing = _get_existing_component(project_path, graph_similar[0]["selector"].split("-", 1)[-1])
    else:
        existing = _get_existing_component(project_path, kebab)
    if existing:
        ok("Loaded existing component for style reference")
    else:
        warn("No similar component found — will generate from scratch")

    # ── Generate ──────────────────────────────────────────────────────────────
    step(6, f"Generate component: {component_name}")
    info(f"Calling OpenCode{f' ({model})' if model else ''} — this may take a few minutes...")

    parts = key.split(":", 1)
    file_key = used_url_file_key or parts[0]
    nid = node_data.get("nodeId") or (parts[1].replace(":", "-") if len(parts) > 1 else "")

    try:
        result_data = _post("/generate", {
            "fileKey": file_key,
            "nodeId": nid,
            "framework": detected_fw,
            "componentName": component_name,
            "designTokens": tokens_str,
            "existingComponent": existing,
            "projectConstraints": scan["constraints"],
            "selectorPrefix": scan["selectorPrefix"],
            "templateSyntax": scan["templateSyntax"],
            "model": model,
        })
    except RuntimeError as e:
        fail(str(e))

    code_ts   = result_data.get("code", "")
    code_html = result_data.get("template", "")
    code_scss = result_data.get("styles", "")

    if not code_ts:
        fail("LLM returned empty code. Check the AI service logs (npm run start:ai).")

    ok(f"Generated: {len(code_ts)} chars .ts  |  {len(code_html)} chars .html  |  {len(code_scss)} chars .scss")

    # ── Quality check ─────────────────────────────────────────────────────────
    step(7, "Code quality check")
    issues = _check_quality(code_ts, code_html, code_scss, scan)
    p0 = [i for i in issues if "[P0]" in i]
    p1 = [i for i in issues if "[P1]" in i]
    p2 = [i for i in issues if "[P2]" in i]

    if not issues:
        ok("No issues found")
    else:
        for i in p0: warn(i)
        for i in p1: info(i)
        for i in p2: info(i)

    # ── Auto-fix P0/P1 via LLM ────────────────────────────────────────────────
    if p0 or p1:
        step(7, "Auto-fix P0/P1 issues via LLM")
        errors_text = "\n".join(p0 + p1)
        info(f"Sending {len(p0)} P0 + {len(p1)} P1 issues to LLM for auto-fix...")
        try:
            fixed = _post("/fix", {
                "ts": code_ts,
                "html": code_html,
                "scss": code_scss,
                "errors": errors_text,
                "framework": detected_fw,
                "model": model,
            })
            new_ts   = fixed.get("code", code_ts)
            new_html = fixed.get("template", code_html)
            new_scss = fixed.get("styles", code_scss)

            # Re-check after fix
            re_issues = _check_quality(new_ts, new_html, new_scss, scan)
            re_p0 = [i for i in re_issues if "[P0]" in i]
            if len(re_p0) < len(p0):
                code_ts, code_html, code_scss = new_ts, new_html, new_scss
                ok(f"Fixed: {len(p0) - len(re_p0)} P0 issue(s) resolved")
                for i in re_p0: warn(f"Remaining: {i}")
            else:
                warn("LLM fix did not improve quality — using original output")
        except Exception as e:
            warn(f"Auto-fix failed: {e} — using original output")

    # ── Generate spec file ────────────────────────────────────────────────────
    step(8, "Generate spec file")
    code_spec = _generate_spec(component_name, kebab, code_ts, code_html, scan, detected_fw, model)
    ok(f"Spec: {len(code_spec)} chars")

    # ── Write files ───────────────────────────────────────────────────────────
    step(9, "Review & write" + ("  [DRY RUN]" if dry_run else ""))
    out_dir = output_dir or scan.get("componentsDir") or str(Path(project_path) / "src" / "app" / "components")
    write_map = _prepare_write_map(out_dir, kebab, code_ts, code_html, code_scss, code_spec, detected_fw)

    print()
    accepted = _show_diff_and_confirm(write_map, project_path, interactive, dry_run)
    if not accepted:
        if not dry_run:
            print("\n  Cancelled — no files written.\n")
        return

    written = _do_write(write_map)
    for f in written:
        ok(f"Written: {_rel(f, project_path)}")

    # ── TypeScript check + auto-fix ───────────────────────────────────────────
    if written:
        step("9b", "TypeScript check")
        _tsc_fix_loop(project_path, written, detected_fw, model)

    # ── Module registration hint ──────────────────────────────────────────────
    if not dry_run and detected_fw == "angular":
        is_standalone = "standalone: true" in code_ts
        if is_standalone:
            info(f"Standalone component — import {component_name}Component wherever needed.")
        else:
            # Prefer graph-resolved module, then filesystem walk
            module_path = graph_module or _find_nearest_module(project_path, out_dir)
            if module_path:
                warn(f"Non-standalone: add {component_name}Component to declarations[] in:")
                info(f"  {module_path}")
            else:
                warn(f"Non-standalone: add {component_name}Component to its NgModule declarations[].")

    # ── Summary ───────────────────────────────────────────────────────────────
    _hr()
    print(f"\n  {'DRY RUN COMPLETE' if dry_run else 'DONE'}  —  {component_name}")
    remaining = _check_quality(code_ts, code_html, code_scss, scan)
    rp0 = [i for i in remaining if "[P0]" in i]
    rp1 = [i for i in remaining if "[P1]" in i]
    rp2 = [i for i in remaining if "[P2]" in i]
    print(f"\n  Quality: P0={len(rp0)}  P1={len(rp1)}  P2={len(rp2)}")
    print()


# ── Task file auto-discovery ─────────────────────────────────────────────────
_ARTIFACT_GLOBS: dict[str, list[str]] = {
    "service":     ["*.service.ts"],
    "guard":       ["*.guard.ts"],
    "pipe":        ["*.pipe.ts"],
    "directive":   ["*.directive.ts"],
    "module":      ["*.module.ts"],
    "resolver":    ["*.resolver.ts"],
    "interceptor": ["*.interceptor.ts"],
    "store":       ["*.store.ts", "*-store.ts"],
    "model":       ["*.model.ts", "*.interface.ts", "*.dto.ts"],
    "routing":     ["*-routing.module.ts", "*.routes.ts"],
    "component":   ["*.component.ts"],
}


def _find_task_files(
    project_path: str,
    task: str,
    artifact_type: str,
    graph_paths: list[str],
    extra_files: list[str],
) -> list[dict]:
    """
    Auto-discover files relevant to the task and return them as
    [{path: rel_path, content: str, exists: bool}].

    Discovery order (higher = preferred):
      1. Explicitly passed via --files
      2. File names / paths extracted from task text
      3. Graph neighbour paths
      4. Artifact-type glob (first 2 matches in src/)
    """
    root = Path(project_path)
    src  = root / "src"
    seen: set[str] = set()
    result: list[dict] = []

    def _add(abs_path: Path, label: str = "") -> None:
        rel = str(abs_path.relative_to(root)).replace("\\", "/")
        if rel in seen:
            return
        seen.add(rel)
        try:
            content = abs_path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            return
        # Hard cap per file — keep total context manageable (3 files × ~1500 = 4500 chars max)
        content = content[:1800]
        result.append({"path": rel, "content": content, "exists": True, "label": label})
        info(f"Auto-read ({label}): {rel} ({len(content)} chars)")

    # 1. --files (explicit)
    for fp in extra_files:
        p = Path(fp) if Path(fp).is_absolute() else root / fp
        if p.exists():
            _add(p, "--files")
        else:
            warn(f"File not found (--files): {fp}")

    # 2. Extract file references from task text
    #    Matches: task.service.ts  |  src/app/foo/bar.service.ts  |  TaskService
    file_name_refs = re.findall(
        r'[\w/-]+\.(?:service|guard|pipe|directive|module|component|resolver|interceptor|store|model|interface|dto|routes)\.ts',
        task, re.IGNORECASE
    )
    # Also extract CamelCase class names like TaskService → task.service.ts
    #                                              RolesStateService → roles-state.service.ts
    class_refs = re.findall(r'\b([A-Z][a-zA-Z]+(?:Service|Guard|Pipe|Directive|Module|Resolver|Interceptor|Store))\b', task)
    for cls in class_refs:
        # Split "RolesStateService" → ["Roles", "State", "Service"]
        words = re.findall(r'[A-Z][a-z0-9]*', cls)
        if len(words) >= 2:
            suffix = words[-1].lower()          # "service" / "guard" etc.
            name   = '-'.join(w.lower() for w in words[:-1])  # "roles-state"
            file_name_refs.append(f"{name}.{suffix}.ts")      # "roles-state.service.ts"
        else:
            # Fallback: full kebab (e.g. single-word names)
            kebab = re.sub(r'(?<!^)(?=[A-Z])', '-', cls).lower()
            file_name_refs.append(kebab + ".ts")

    for ref in file_name_refs:
        fname = Path(ref).name  # strip any leading path
        if src.exists():
            matches = sorted(src.rglob(f"**/{fname}"))
            for m in matches[:2]:
                _add(m, "task-text")
        if len(result) >= 6:
            break

    # If task-text found the exact target file, skip graph + type-pattern to save tokens.
    # The target file itself serves as both context and pattern reference.
    task_text_count = sum(1 for fd in result if fd.get("label") == "task-text")
    if task_text_count > 0:
        return result[:3]  # target file(s) only — no extra files needed

    # 3. Graph neighbour paths (only when no exact file found above)
    for gp in graph_paths:
        if len(result) >= 3:
            break
        p = root / gp
        if p.exists():
            _add(p, "graph")

    # 4. Always include one same-type file as style reference (only when no task-text match)
    #    This ensures the LLM sees the correct @Injectable / CanActivateFn / PipeTransform pattern
    if artifact_type and artifact_type in _ARTIFACT_GLOBS:
        type_suffixes = [g.replace("*", "") for g in _ARTIFACT_GLOBS[artifact_type]]
        has_type = any(fd["path"].endswith(s) for s in type_suffixes for fd in result)
        if not has_type and src.exists():
            for glob in _ARTIFACT_GLOBS[artifact_type]:
                candidates = sorted(src.rglob(f"**/{glob}"))
                if candidates:
                    _add(candidates[0], "type-pattern")
                    break  # one pattern file is enough

    return result[:3]  # max 3 files to stay safely under 6000 TPM


# ── CLI entry point ───────────────────────────────────────────────────────────
def run_task(
    task: str,
    project_path: str,
    framework: str = "",
    artifact_type: str = "",
    files_to_read: list[str] | None = None,
    output_dir: str = "",
    dry_run: bool = False,
    interactive: bool = True,
    model: str = "",
) -> None:
    """
    Execute any Angular/React coding task — not limited to component generation.
    Generates/modifies services, guards, pipes, directives, modules, routing,
    models, interceptors, stores, or any other file.
    """
    _hr()
    step("T", f"Coding task: {task[:80]}")

    # ── Scan project ──────────────────────────────────────────────────────────
    step("T.1", "Scan project")
    scan = _scan_project(project_path)
    detected_fw = framework or scan.get("framework", "angular")
    prefix      = scan.get("selectorPrefix", "app").rstrip("-")
    syntax      = scan.get("templateSyntax", "legacy")
    constraints: list[str] = scan.get("constraints", [])
    ok(f"Framework: {detected_fw}  prefix: {prefix}-  syntax: {syntax}")

    # ── Auto-detect artifact type if not supplied ─────────────────────────────
    if not artifact_type:
        task_lower = task.lower()
        # CamelCase class names like TaskService → "service"
        cls_match = re.findall(
            r'\b[A-Z][a-zA-Z]+(Service|Guard|Pipe|Directive|Module|Resolver|Interceptor|Store)\b',
            task
        )
        if cls_match:
            artifact_type = cls_match[0].lower()
        else:
            # Keyword scan
            for at in _ARTIFACT_GLOBS:
                if at in task_lower:
                    artifact_type = at
                    break
        if artifact_type:
            info(f"Auto-detected artifact type: {artifact_type}")

    # ── Code graph — find semantically related files ──────────────────────────
    step("T.2", "Analyse code graph")
    graph_paths: list[str] = []
    existing_pattern = ""
    try:
        # Build a keyword from artifact type + nouns in the task
        # e.g. "Add method to TaskService" + artifact=service → "task service"
        nouns = re.findall(r'\b[A-Z][a-zA-Z]{2,}\b', task)[:4]  # CamelCase words
        kw_parts = ([artifact_type] if artifact_type else []) + [
            re.sub(r'(?<!^)(?=[A-Z])', '-', n).lower() for n in nouns
        ]
        kw = ' '.join(kw_parts[:3]) or task.split()[0].lower()
        graph_info = _analyse_code_graph(project_path, kw, kw.replace(' ', '-'))
        if not graph_info.get("skipped"):
            stats = graph_info.get("stats", {})
            ok(f"Graph indexed: {stats.get('components', '?')} components  "
               f"{stats.get('modules', '?')} modules  {stats.get('services', '?')} services")
            similar = graph_info.get("similar_components", [])
            # For service/guard/pipe tasks: prefer files whose path matches the artifact type
            if artifact_type and artifact_type != "component":
                similar = sorted(
                    similar,
                    key=lambda s: 0 if artifact_type in s.get("path", "") else 1,
                )
            graph_paths = [s["path"] for s in similar if s.get("path")][:2]
            if graph_paths:
                info(f"Graph matched: {graph_paths}")
        else:
            warn(f"Code graph: {graph_info.get('error', 'unavailable')}")
    except Exception as e:
        warn(f"Code graph error: {e}")

    # ── Auto-discover + read all relevant files ────────────────────────────────
    step("T.3", "Discover & read relevant files")
    discovered = _find_task_files(
        project_path, task, artifact_type, graph_paths, files_to_read or []
    )
    # Build lookup: rel_path / filename → abs_path (used when resolving modify targets)
    known_files: dict[str, Path] = {}
    for fd in discovered:
        rel = fd["path"]
        known_files[rel] = Path(project_path) / rel
        known_files[Path(rel).name] = Path(project_path) / rel

    if discovered:
        ok(f"Context files ({len(discovered)}): {[f['path'] for f in discovered]}")
        if not existing_pattern:
            # Prefer a file matching the artifact type so the LLM sees the right pattern
            type_suffixes = [g.replace("*", "") for g in (_ARTIFACT_GLOBS.get(artifact_type, []) if artifact_type else [])]
            best = next(
                (fd for fd in discovered if any(fd["path"].endswith(s) for s in type_suffixes)),
                discovered[0]
            )
            existing_pattern = best["content"][:1500]
            info(f"Pattern loaded from: {best['path']}")
    else:
        info("No existing files found — will generate from scratch")

    # ── Design tokens ──────────────────────────────────────────────────────────
    design_tokens = _get_design_tokens(project_path)

    # ── Call /task ─────────────────────────────────────────────────────────────
    step("T.4", "Generate code (LLM)")
    info(f"Sending {len(discovered)} existing file(s) as context...")
    existing_files_payload = [
        {
            "path": f["path"],
            "content": f["content"],
            # Type-pattern files are reference-only — LLM should not modify them
            "action": "read_only" if f.get("label") == "type-pattern" else "modify",
        }
        for f in discovered
    ]
    try:
        result = _post("/task", {
            "task":            task,
            "projectPath":     project_path,
            "framework":       detected_fw,
            "artifactType":    artifact_type,
            "selectorPrefix":  prefix,
            "templateSyntax":  syntax,
            "designTokens":    design_tokens,
            "constraints":     constraints,
            "existingPattern": existing_pattern,
            "existingFiles":   existing_files_payload,
            "model":           model,
        })
    except RuntimeError as e:
        fail(str(e))

    detected_type = result.get("artifactType", artifact_type or "any")
    files: list[dict] = result.get("files", [])

    # Build set of read_only paths so we can skip them if LLM returns them anyway
    read_only_paths: set[str] = {
        Path(f["path"]).name
        for f in discovered
        if f.get("label") == "type-pattern"
    }

    ok(f"Artifact type: {detected_type}  →  {len(files)} file(s) returned")

    # ── Build write map, show diff, confirm, write ────────────────────────────
    step("T.5", "Review & write" + ("  [DRY RUN]" if dry_run else ""))
    write_map: dict[str, str] = {}
    skipped: list[str] = []

    for file_op in files:
        rel_path = file_op.get("path", "unknown.ts")
        content  = file_op.get("content", "")
        action   = file_op.get("action", "create")

        if not content.strip():
            warn(f"Empty content for {rel_path} — skipping")
            continue
        if Path(rel_path).name in read_only_paths:
            skipped.append(rel_path)
            continue

        abs_path = _resolve_write_path(
            rel_path, action, project_path, output_dir, known_files,
            framework=detected_fw,
        )
        write_map[str(abs_path)] = content

    if skipped:
        for p in skipped:
            info(f"Skipping read-only pattern file: {p}")

    print()
    accepted = _show_diff_and_confirm(write_map, project_path, interactive, dry_run)
    if not accepted:
        if not dry_run:
            print("\n  Cancelled — no files written.\n")
        _hr()
        print(f"\n  {'DRY RUN COMPLETE' if dry_run else 'DONE'}  —  task finished\n")
        return

    written: list[str] = _do_write(write_map)
    for f in written:
        try:
            label = str(Path(f).relative_to(Path(project_path)))
        except ValueError:
            label = f
        ok(f"Written: {label}")

    # ── TypeScript check + auto-fix ───────────────────────────────────────────
    if written:
        step("T.6", "TypeScript check")
        _tsc_fix_loop(project_path, written, detected_fw, model)

    _hr()
    print(f"\n  {'DRY RUN COMPLETE' if dry_run else 'DONE'}  —  task finished\n")


def main():
    parser = argparse.ArgumentParser(
        description="figma-dev independent agent — Figma → production UI/code artifacts",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "project_path",
        nargs="?",
        default="",
        help="Project folder or file path; defaults to the current directory",
    )
    parser.add_argument("--name",      default="", help="Component name (PascalCase)")
    parser.add_argument("--framework", default="", choices=["angular", "react", ""])
    parser.add_argument("--output",    default="", help="Output folder")
    parser.add_argument("--node",      default="", help="Specific Figma node ID")
    parser.add_argument("--dry-run",   action="store_true")
    parser.add_argument("--no-interactive", action="store_true",
                        help="CI mode: skip all prompts")
    parser.add_argument("--no-menu", action="store_true",
                        help="Use the direct pipeline instead of the conversational loop")
    parser.add_argument("--mock-node", action="store_true",
                        help="Attach a dummy Figma design for conversational-loop testing")
    parser.add_argument("--model", default="",
                        help="OpenCode model ID; see `opencode models` or /models")
    # ── Task mode args ────────────────────────────────────────────────────────
    parser.add_argument(
        "--task", default="",
        metavar="DESCRIPTION",
        help=(
            'Natural language coding task — generates/modifies ANY Angular file type. '
            'Examples: '
            '"Create a TaskService that fetches tasks from /api/tasks" | '
            '"Add an auth guard that checks the user role" | '
            '"Create a date-format pipe" | '
            '"Add a method loadTasks() to src/app/services/task.service.ts"'
        ),
    )
    parser.add_argument(
        "--files", nargs="+", default=[],
        metavar="FILE",
        help="Files to READ before executing --task (relative to project root or absolute). "
             "Use this when you want the LLM to modify existing files.",
    )
    parser.add_argument(
        "--artifact", default="",
        choices=["component", "service", "guard", "pipe", "directive", "module",
                 "model", "store", "resolver", "interceptor", "routing", "modify", "any"],
        help="Override artifact type detection (optional — auto-detected from --task description)",
    )
    args = parser.parse_args()

    interactive = not args.no_interactive

    # ── Banner ────────────────────────────────────────────────────────────────
    print(f"\n{'═' * 64}")
    print(f"  figma-dev agent  v2.1  —  {datetime.now().strftime('%H:%M:%S')}")
    print(f"{'═' * 64}")

    # ── Service health check ──────────────────────────────────────────────────
    h = _check_service()

    # ── Project path ─────────────────────────────────────────────────────────
    project = _resolve_project_path(args.project_path)
    if not project:
        fail("Could not resolve a project folder from the current directory.")
    info(f"Project : {project}")

    # ── Interactive conversational loop ───────────────────────────────────────
    # Direct flags remain stable for scripts and CI. A bare `figma-dev` gets a
    # persistent agent session using the selected Figma node as design context.
    has_direct_action = any((args.task, args.node, args.name, args.output, args.framework, args.dry_run))
    if interactive and not args.no_menu and not has_direct_action:
        # Design context is optional. Start the conversation immediately and
        # let the user attach or switch nodes with /node when needed.
        node_id = "mock:1" if args.mock_node else ""
        session_model = args.model or str(h.get("model", ""))
        _interactive_agent_loop(project, session_model, node_id, mock_node=args.mock_node)
        return

    # ── TASK MODE — bypass Figma pipeline entirely ────────────────────────────
    if args.task:
        run_task(
            task=args.task,
            project_path=project,
            framework=args.framework,
            artifact_type=args.artifact,
            files_to_read=args.files or [],
            output_dir=args.output,
            dry_run=args.dry_run,
            interactive=interactive,
            model=args.model,
        )
        return

    # ── Figma node source ────────────────────────────────────────────────────
    store    = _load_store()
    figma_url = ""
    node_id   = args.node

    if not node_id:
        latest = _pick_node(store) if store else None
        if latest:
            _, nd = latest
            node_name = nd.get("nodeName") or nd.get("name", "?")
            node_type = nd.get("nodeType", "?")
            meta = nd.get("metadata", "{}")
            if isinstance(meta, str):
                try: meta = json.loads(meta)
                except Exception: meta = {}
            w, h2 = meta.get("width", "?"), meta.get("height", "?")
            print(f"\n  Last extracted node:  '{node_name}'  ({node_type}, {w}×{h2}px)")
            if interactive:
                raw = ask(
                    "Press Enter to use this node, or paste a Figma URL for a different one",
                    default="",
                )
                if raw and "figma.com" in raw:
                    figma_url = raw
        else:
            if interactive:
                print("\n  Plugin store is empty.")
                print("  Options:")
                print("    A) Figma Desktop → select component → Plugins → figma-dev → Extract Selected")
                print("       Then press Enter here once done.")
                print("    B) Enter the project after extracting the node in Figma Desktop")
                ask("Press Enter after extracting via the plugin", default="")
            else:
                fail(
                    "Plugin store is empty and --no-interactive is set.\n"
                    "       Extract a component in Figma Desktop first."
                )

    # ── Component name ────────────────────────────────────────────────────────
    component_name = args.name
    if not component_name and interactive:
        default_name = ""
        if not figma_url and not node_id:
            nd_result = _pick_node(store)
            if nd_result:
                _, nd = nd_result
                default_name = _to_pascal(nd.get("nodeName") or nd.get("name", ""))
        component_name = ask("Component name", default=default_name or "MyComponent")

    # ── Output folder ─────────────────────────────────────────────────────────
    out = args.output
    if out and not Path(out).is_absolute():
        out = str(Path(project) / out)

    # ── Confirm ───────────────────────────────────────────────────────────────
    if interactive and not args.dry_run:
        print(f"\n  About to generate:")
        info(f"Component : {component_name or '(derived from node name)'}")
        info(f"Project   : {project}")
        if figma_url:
            info(f"Figma URL : {figma_url}")
        confirm = ask("Press Enter to start, or type n to cancel", default="")
        if confirm.lower() == "n":
            print("  Cancelled.")
            return

    print()
    run(
        project_path=project,
        component_name=component_name,
        framework=args.framework,
        output_dir=out,
        node_id=node_id,
        dry_run=args.dry_run,
        figma_url=figma_url,
        interactive=interactive,
        model=args.model,
    )


if __name__ == "__main__":
    main()
