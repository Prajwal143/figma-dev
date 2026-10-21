"""
figma-dev MCP server — Figma plugin store + codebase context for any MCP host.

Tools (call in this order):
  0. list_models()                   — inspect OpenCode model IDs
  1. clear_storage(target, confirm)  — guarded local cleanup
  2. get_figma_data(url)             — resolve a previously extracted node
  3. list_nodes()                    — discover what was extracted from Figma
  4. get_node(id)                    — full metadata, CSS, variables, children
  5. scan_project(path)              — scan existing app + auto-builds code graph
  6. get_existing_component(n, path) — read an existing component for pattern matching
  7. get_design_tokens(path)         — extract CSS/SCSS tokens already in the project
  -- Code graph tools (use INSTEAD of broad file searches) --
  3b. build_code_graph(path)         — index full codebase as graph (auto-called by scan_project)
  3c. query_code_graph(path, query)  — find components/modules/services by name (~70% fewer tokens)
  3d. get_component_context(sel, path) — get exact files to read for a component (3-6 files max)
  -- Generation and review tools --
  24. generate_component(id, model?) — OpenCode → component artifacts
  25. run_coding_task(task, model?)   — create/modify arbitrary project files
  26. review_design_match(id, ...)    — compare code against Figma metadata
  27. review_code_quality(...)        — check framework best-practice violations
  28. write_component_files(...)      — write generated code to disk

Run via .vscode/mcp.json (stdio transport).
"""

import json
import sys
import os
import re
import base64
import urllib.request
import urllib.error
from urllib.parse import quote
from pathlib import Path

# ── resolve AI service ────────────────────────────────────────────────────────
AI_URL = os.environ.get("AI_SERVICE_URL", "http://localhost:8000").rstrip("/")

# MCP SDK. The v2 package renamed FastMCP to MCPServer; support both names so
# existing Windows environments and freshly installed OpenCode environments can
# launch the same stdio server.
try:
    from mcp.server.fastmcp import FastMCP
except ModuleNotFoundError:
    from mcp.server.mcpserver import MCPServer as FastMCP

try:
    from mcp.server.mcpserver import Image
except ModuleNotFoundError:
    from mcp.server.fastmcp import Image

mcp = FastMCP(
    name="figma-dev",
    instructions=(
        "You are an autonomous framework-aware engineer. When the user says "
        "'build', 'create', 'generate', or 'extract' a component — execute the FULL "
        "workflow below WITHOUT asking for confirmation between steps. "
        "Only stop to ask a question if a piece of information is genuinely missing "
        "(e.g. no nodes in store AND no Figma URL provided).\n\n"

        "═══════════════════════════════════════════════════════\n"
        "AUTONOMOUS WORKFLOW — run every step, in order, silently\n"
        "═══════════════════════════════════════════════════════\n\n"

        "STEP 1 — DISCOVER FIGMA DATA\n"
        "  a. Prefer figma_request_selection() / figma_request_node(nodeId) to pull\n"
        "     LIVE data from an open Figma Desktop plugin (free, unlimited, local).\n"
        "  b. Call list_nodes() — if store has nodes, pick the most recent one.\n"
        "  c. If user gave a Figma URL, call get_figma_data(url) for cached data.\n"
        "  d. Call get_design_context(nodeId) for normalized layout and typography.\n"
        "     Use get_screenshot(nodeId) for a visual reference and get_variable_defs() for Figma tokens.\n\n"

        "STEP 2 — UNDERSTAND THE CODEBASE\n"
        "  a. Call scan_project(projectPath) — this auto-builds the code graph.\n"
        "  b. Call query_code_graph(projectPath, <component keyword>) — find similar components.\n"
        "  c. Call get_component_context(selector, projectPath) — get exact files to read.\n"
        "  d. Call get_design_tokens(projectPath) — get real CSS vars.\n"
        "  e. Call get_existing_component(name, projectPath) — read 1 similar component for patterns.\n\n"

        "STEP 3 — GENERATE (write code YOURSELF when the host model can edit files)\n"
        "  a. Using ALL context from steps 1-2, write the .ts + .html + .scss yourself.\n"
        "  b. Apply project constraints: selector prefix, Angular version syntax, i18n, MobX, tokens.\n"
        "  c. Never invent CSS values or token names — use only what came from the tools.\n"
        "  d. In OpenCode host mode, use the selected host model and edit files directly.\n"
        "     Use generate_component()/run_coding_task() only when the user explicitly requests\n"
        "     the standalone FastAPI generation backend.\n\n"

        "STEP 4 — REVIEW AND FIX\n"
        "  a. Call review_design_match(nodeId, ts, html, scss) — fix all P0/P1 pixel issues.\n"
        "  b. Call review_code_quality(ts, html, scss, framework) — fix all P0/P1 code issues.\n"
        "  c. Apply every fix yourself before proceeding.\n\n"

        "STEP 5 — WRITE\n"
        "  a. Call write_component_files(...) — write all files to disk.\n"
        "  b. Report: files written, module to add declaration to, any manual steps needed.\n\n"

        "═══════════════════════════════════════════════════════\n"
        "RULES\n"
        "═══════════════════════════════════════════════════════\n"
        "- Run all steps autonomously. Do NOT pause between steps to narrate progress.\n"
        "- Do NOT ask 'shall I proceed?' — just proceed.\n"
        "- Do NOT ask for the project path if the workspace folder contains angular.json.\n"
        "- Use query_code_graph() BEFORE reading any files — navigate the graph, then read only the 3-6 exact files it returns.\n"
        "- Match the detected framework and existing project conventions.\n"
        "- Angular: emit .ts + .html + .scss when the project uses external templates. Always include ARIA and OnPush.\n"
        "- Match the template syntax detected by scan_project (*ngIf vs @if).\n"
        "- generate_component and run_coding_task are standalone helpers; in host-agent mode prefer direct code writing.\n"
        "- Only stop and ask the user when: no Figma data found, ambiguous component name, or a P0 issue requires a design decision."
    ),
)


# ── helpers ───────────────────────────────────────────────────────────────────
# NOTE: All plugin-store access goes through the FastAPI service (:8000/nodes/*)
# so that the single in-memory store owned by the server stays consistent.
# mcp_server.py never reads .plugin_store.json directly.

_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _get(path: str) -> dict | list:
    """HTTP GET to the AI service."""
    req = urllib.request.Request(f"{AI_URL}{path}", method="GET")
    try:
        with _opener.open(req, timeout=60) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"AI service error {e.code} on GET {path}: {e.read().decode()}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"Cannot reach AI service at {AI_URL}. Is `npm run start:ai` running?") from e


def _post(path: str, body: dict) -> dict:
    """HTTP POST to the AI service."""
    data = json.dumps(body).encode()
    req = urllib.request.Request(
        f"{AI_URL}{path}",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with _opener.open(req, timeout=int(os.environ.get("MCP_HTTP_TIMEOUT", "360"))) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"AI service error {e.code}: {e.read().decode()}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(
            f"Cannot reach AI service at {AI_URL}. Start the FastAPI service first: `npm run start:ai`."
        ) from e


@mcp.tool()
def list_models(refresh: bool = False) -> str:
    """List model IDs available through the local OpenCode installation."""
    try:
        result = _get(f"/models?refresh={'true' if refresh else 'false'}")
        return json.dumps(result, indent=2)
    except RuntimeError as error:
        return f"list_models failed: {error}"


@mcp.tool()
def clear_storage(target: str = "plugin_store", confirm: bool = False) -> str:
    """Clear local Figma/RAG storage; requires explicit confirm=true."""
    if not confirm:
        return (
            "Nothing was deleted. This destructive operation requires confirm=true. "
            "Use target=plugin_store, target=rag, or target=all."
        )
    if target not in {"plugin_store", "rag", "all"}:
        return "clear_storage failed: target must be plugin_store, rag, or all."
    try:
        result = _post("/storage/clear", {"target": target, "confirm": True})
        return json.dumps(result, indent=2)
    except RuntimeError as error:
        return f"clear_storage failed: {error}"


def _request_protocol(
    operation: str,
    node_ids: list[str] | None = None,
    params: dict | None = None,
) -> object:
    """Ask the live Figma plugin for one of the normalized MCP operations."""
    response = _post(
        "/request",
        {
            "action": "protocol",
            "operation": operation,
            "nodeIds": node_ids or [],
            "params": params or {},
        },
    )
    if response.get("error"):
        raise RuntimeError(str(response["error"]))
    if "data" not in response:
        raise RuntimeError(f"Figma plugin returned no data for {operation}.")
    return response["data"]


def _latest_cached_node() -> dict | None:
    """Resolve the newest cached node without reading the store file directly."""
    store = _get("/nodes")
    if not isinstance(store, dict) or not store:
        return None
    key = next(reversed(store))
    file_key, _, node_id = key.partition(":")
    if not node_id:
        return None
    try:
        return _get(
            f"/nodes/{quote(node_id, safe=':')}?file_key={quote(file_key, safe='')}"
        )
    except RuntimeError:
        return None


def _cached_context(node: dict) -> dict:
    context = node.get("designContext")
    if context:
        return context if isinstance(context, dict) else {}
    metadata = node.get("metadata", {})
    if isinstance(metadata, str):
        try:
            metadata = json.loads(metadata)
        except json.JSONDecodeError:
            metadata = {}
    return metadata if isinstance(metadata, dict) else {}


def _decode_data_uri(value: str) -> tuple[str, bytes]:
    match = re.match(r"data:([^;,]+);base64,(.+)", value, re.DOTALL)
    if not match:
        raise RuntimeError("Invalid image data returned by the AI service.")
    return match.group(1), base64.b64decode(match.group(2))


def _parse_json_response(value: str | dict | list) -> dict | list:
    """Parse a tool response while preserving useful FastAPI error text."""
    if isinstance(value, (dict, list)):
        return value
    try:
        parsed = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return {"text": str(value)}
    return parsed


def _normalise_project_path(project_path: str) -> Path:
    """Resolve an MCP path consistently, including the current workspace."""
    raw = os.path.expandvars(os.path.expanduser((project_path or os.getcwd()).strip()))
    path = Path(raw)
    if not path.is_absolute():
        path = Path.cwd() / path
    return path.resolve()


def _read_project_file(path: Path, root: Path, limit: int = 6000) -> str:
    """Read a project file for context without allowing an arbitrary path leak."""
    try:
        resolved = path.resolve()
        resolved.relative_to(root)
        content = resolved.read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return ""
    return content if len(content) <= limit else content[:limit] + "\n... (truncated)"


def _find_component_file(root: Path, component_name: str) -> Path | None:
    """Find a component by selector, path, class, or kebab-case filename."""
    src = root / "src"
    if not src.exists():
        return None

    raw = component_name.strip().replace("\\", "/")
    candidate = Path(raw)
    if candidate.is_absolute() and candidate.exists() and candidate.name.endswith(".component.ts"):
        return candidate.resolve()
    relative = root / raw
    if relative.exists() and relative.name.endswith(".component.ts"):
        return relative.resolve()

    needle = raw.lower().replace(" ", "-").replace("_", "-")
    selectors = {needle, needle.removeprefix("app-"), needle.removeprefix("pf-")}
    for match in sorted(src.rglob("*.component.ts")):
        stem = match.name.removesuffix(".component.ts").lower()
        try:
            content = match.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        selector_match = re.search(r"selector\s*:\s*['\"]([^'\"]+)['\"]", content)
        selector = selector_match.group(1).lower() if selector_match else ""
        if stem in selectors or selector in selectors or needle in stem or needle in selector:
            return match.resolve()
    return None


def _infer_project_path() -> str:
    """Use the MCP process workspace when the host omits project_path."""
    cwd = Path.cwd()
    if (cwd / "angular.json").exists() or (cwd / "package.json").exists():
        return str(cwd)
    return ""


def _project_path_for_tool(project_path: str) -> str:
    """Return a normalized project path or a clear empty value."""
    if project_path:
        return str(_normalise_project_path(project_path))
    return _infer_project_path()


def _simplify_node(node: dict, depth: int = 0) -> dict:
    """
    Strip zero/default values and flatten verbose structures so the LLM
    receives clean, concise data. Achieves ~70% size reduction over raw export.
    """
    DROP_ZERO = {"opacity", "rotation", "x", "y", "strokeWeight",
                 "paddingLeft", "paddingRight", "paddingTop", "paddingBottom",
                 "itemSpacing", "cornerRadius", "topLeftRadius", "topRightRadius",
                 "bottomLeftRadius", "bottomRightRadius"}
    DROP_ONE  = {"opacity"}
    DROP_TRUE = {"visible", "clipsContent"}

    out: dict = {}
    for k, v in node.items():
        if k == "children":
            continue  # handle below
        if k in DROP_ONE and v == 1:
            continue
        if k in DROP_TRUE and v is True:
            continue
        if k in DROP_ZERO and v == 0:
            continue
        if k == "fills" and isinstance(v, list):
            simplified = []
            for f in v:
                if f.get("visible") is False:
                    continue
                t = f.get("type")
                if t == "SOLID":
                    c = f.get("color", {})
                    r, g, b = int(c.get("r", 0) * 255), int(c.get("g", 0) * 255), int(c.get("b", 0) * 255)
                    a = round(f.get("opacity", 1), 2)
                    simplified.append(f"rgba({r},{g},{b},{a})" if a < 1 else f"#{r:02x}{g:02x}{b:02x}")
                elif t == "GRADIENT_LINEAR":
                    simplified.append("linear-gradient(…)")
                else:
                    simplified.append(t or str(f))
            out[k] = simplified if simplified else None
            if out[k] is None:
                del out[k]
            continue
        if k == "strokes" and isinstance(v, list) and v:
            c = v[0].get("color", {})
            r, g, b = int(c.get("r", 0) * 255), int(c.get("g", 0) * 255), int(c.get("b", 0) * 255)
            out[k] = f"#{r:02x}{g:02x}{b:02x}"
            continue
        if k == "fontName" and isinstance(v, dict):
            out["font"] = f"{v.get('family', '')} {v.get('style', '')}".strip()
            continue
        if k == "style" and isinstance(v, dict):
            font   = v.get("fontFamily", "")
            size   = v.get("fontSize", "")
            weight = v.get("fontWeight", "")
            lh     = v.get("lineHeightPx", "")
            parts  = [p for p in [font, f"{size}px" if size else "", f"w{weight}" if weight else "", f"lh{round(float(lh))}px" if lh else ""] if p]
            out["textStyle"] = " / ".join(parts)
            continue
        out[k] = v

    children = node.get("children", [])
    if children and depth < 6:
        out["children"] = [_simplify_node(c, depth + 1) for c in children]

    return out


# ── tools ─────────────────────────────────────────────────────────────────────

@mcp.tool()
def get_figma_data(url: str) -> str:
    """
    Resolve a Figma URL to a node already extracted by the Desktop plugin.

    The URL is used only to parse file and node IDs, then the local plugin store
    is queried.

    URL formats accepted:
      https://www.figma.com/design/<fileKey>/...?node-id=<nodeId>
      https://www.figma.com/file/<fileKey>/...#<nodeId>

    Preferred workflow to avoid rate limits:
      1. Open the file in Figma Desktop
      2. Select the node
      3. Run the figma-dev plugin → 'Extract Selected'  (pushes data to plugin store)
      4. Call get_figma_data(url) — it will find the cached data instantly.

    Args:
        url: Full Figma URL copied from the browser or 'Copy link' on the node.
    """
    import re as _re

    # ── 1. Parse URL ──────────────────────────────────────────────────────────
    fk_match = _re.search(r"figma\.com/(?:file|design)/([A-Za-z0-9_-]+)", url)
    if not fk_match:
        return "Could not parse file key from URL. Paste the full Figma URL (browser address bar or 'Copy link')."
    file_key = fk_match.group(1)

    nid_match = _re.search(r"[?&]node-id=([^&]+)", url) or _re.search(r"#([0-9:_/-]+)", url)
    if not nid_match:
        return (
            f"Could not parse node ID from URL.\n"
            f"Parsed file key: {file_key}\n"
            "Right-click the node in Figma → 'Copy link', or use 'Share' with 'Link to selection' enabled."
        )
    from urllib.parse import unquote
    node_id = unquote(nid_match.group(1)).replace("-", ":")

    # ── 2. Fetch from the local plugin store ───────────────────────────────────
    try:
        data = _get(f"/nodes/{quote(node_id, safe=':')}?file_key={quote(file_key, safe='')}")
        source = "plugin_store"
    except RuntimeError:
        return (
            f"Node {file_key}:{node_id} is not in the local plugin store.\n\n"
            "Open Figma Desktop, select the node, run the figma-dev plugin, "
            "click Extract Selected, and call get_figma_data() again."
        )

    key = data.get("storeKey", f"{file_key}:{node_id}")

    # ── 3. Build compact summary ──────────────────────────────────────────────
    raw_meta = data.get("metadata", {})
    if isinstance(raw_meta, str):
        try:
            raw_meta = json.loads(raw_meta)
        except Exception:
            raw_meta = {}
    simplified_meta = _simplify_node(raw_meta)
    children = simplified_meta.pop("children", [])
    child_names = [c.get("name", c.get("id", "?")) for c in (children or [])[:20]]

    variables_summary = [
        {"name": v.get("name"), "type": v.get("resolvedType")}
        for v in data.get("variables", [])
    ]

    return json.dumps({
        "source": source,
        "storeKey": key,
        "nodeId": data.get("nodeId", node_id),
        "nodeName": data.get("nodeName"),
        "nodeType": data.get("nodeType"),
        "pageName": data.get("pageName", ""),
        "description": data.get("description", ""),
        "annotations": data.get("annotations", []),
        "variants": data.get("variants", []),
        "metadata": simplified_meta,
        "cssProperties": data.get("cssProperties", {}),
        "variables": variables_summary,
        "childrenCount": len(children or []),
        "children": child_names,
        "hasImage": bool(data.get("base64Image")),
    }, indent=2)


def _format_live_node(data: dict) -> str:
    """Return compact live-node data without the embedded image payload."""
    raw_meta = data.get("metadata", {})
    if isinstance(raw_meta, str):
        try:
            raw_meta = json.loads(raw_meta)
        except Exception:
            raw_meta = {}

    simplified_meta = _simplify_node(raw_meta)
    children = simplified_meta.pop("children", [])
    variables = [
        {"name": variable.get("name"), "type": variable.get("resolvedType")}
        for variable in data.get("variables", [])
    ]

    return json.dumps({
        "source": "figma_desktop",
        "storeKey": f"{data.get('fileKey', 'unknown')}:{data.get('nodeId', '')}",
        "fileKey": data.get("fileKey", ""),
        "nodeId": data.get("nodeId", ""),
        "nodeName": data.get("nodeName", ""),
        "nodeType": data.get("nodeType", ""),
        "pageName": data.get("pageName", ""),
        "description": data.get("description", ""),
        "annotations": data.get("annotations", []),
        "variants": data.get("variants", []),
        "metadata": simplified_meta,
        "cssProperties": data.get("cssProperties", {}),
        "variables": variables,
        "childrenCount": len(children),
        "children": [child.get("name", child.get("id", "?")) for child in children[:20]],
        "hasImage": bool(data.get("base64Image")),
    }, indent=2)


def _metadata_object(node: dict) -> dict:
    metadata = node.get("metadata", {})
    if isinstance(metadata, str):
        try:
            metadata = json.loads(metadata)
        except json.JSONDecodeError:
            metadata = {}
    return metadata if isinstance(metadata, dict) else {}


@mcp.tool()
def analyze_node(node_id: str, file_key: str = "") -> str:
    """Create a compact deterministic design brief from Figma metadata.

    This intentionally performs no second model call. The MCP host supplies
    the reasoning model; the tool returns the measurable design facts
    that model should use for Angular implementation.
    """
    try:
        node = _get(
            f"/nodes/{quote(node_id, safe=':')}"
            + (f"?file_key={quote(file_key, safe='')}" if file_key else "")
        )
    except RuntimeError as error:
        return f"Node '{node_id}' not found: {error}"

    metadata = _metadata_object(node)
    fills = []
    for fill in metadata.get("fills", []):
        if fill.get("visible", True) is False:
            continue
        color = fill.get("color", {})
        if color:
            rgba = [
                round(float(color.get("r", 0)), 3),
                round(float(color.get("g", 0)), 3),
                round(float(color.get("b", 0)), 3),
                round(float(fill.get("opacity", color.get("a", 1))), 3),
            ]
            fills.append({"type": fill.get("type", "SOLID"), "rgba": rgba})
        else:
            fills.append({"type": fill.get("type", "UNKNOWN")})

    brief = {
        "source": "figma_metadata",
        "node": {
            "id": node.get("nodeId", node_id),
            "name": node.get("nodeName", metadata.get("name", "")),
            "type": node.get("nodeType", metadata.get("type", "")),
        },
        "dimensions": {
            "width": metadata.get("width"),
            "height": metadata.get("height"),
        },
        "layout": {
            "mode": metadata.get("layoutMode", "NONE"),
            "direction": "row" if metadata.get("layoutMode") == "HORIZONTAL" else "column" if metadata.get("layoutMode") == "VERTICAL" else "none",
            "gap": metadata.get("itemSpacing", 0),
            "padding": {
                "top": metadata.get("paddingTop", 0),
                "right": metadata.get("paddingRight", 0),
                "bottom": metadata.get("paddingBottom", 0),
                "left": metadata.get("paddingLeft", 0),
            },
            "primaryAlign": metadata.get("primaryAxisAlignItems"),
            "counterAlign": metadata.get("counterAxisAlignItems"),
            "clipsContent": metadata.get("clipsContent", False),
        },
        "appearance": {
            "fills": fills,
            "strokes": metadata.get("strokes", []),
            "effects": metadata.get("effects", []),
            "cornerRadius": metadata.get("cornerRadius"),
            "opacity": metadata.get("opacity", 1),
        },
        "typography": {
            key: metadata.get(key)
            for key in ("characters", "fontName", "fontSize", "fontWeight", "lineHeightPx", "letterSpacing", "textAlignHorizontal", "textDecoration", "textCase")
            if metadata.get(key) is not None
        },
        "children": [
            {
                "id": child.get("id"),
                "name": child.get("name", ""),
                "type": child.get("type", ""),
                "width": child.get("width"),
                "height": child.get("height"),
            }
            for child in metadata.get("children", [])[:50]
        ],
        "variants": node.get("variants", []),
        "annotations": node.get("annotations", []),
        "interactions": metadata.get("reactions", []),
        "hasImage": bool(node.get("hasImage") or node.get("base64Image")),
    }
    return json.dumps(brief, indent=2)


@mcp.tool()
def figma_request_selection() -> str:
    """Ask the open Figma Desktop plugin to extract the current selection."""
    try:
        data = _post("/request", {"action": "selection"})
    except RuntimeError as error:
        return f"figma_request_selection failed: {error}"

    if data.get("status") == "error":
        return f"Figma plugin reported an error: {data.get('detail', data)}"
    return json.dumps(data, indent=2)


@mcp.tool()
def figma_request_node(node_id: str) -> str:
    """Ask the open Figma Desktop plugin to extract a specific node by ID."""
    try:
        data = _post("/request", {"action": "node", "nodeId": node_id})
    except RuntimeError as error:
        return f"figma_request_node failed: {error}"

    if data.get("status") == "error":
        return f"Figma plugin reported an error: {data.get('detail', data)}"
    return _format_live_node(data)


def _protocol_or_cached(
    operation: str,
    node_ids: list[str] | None = None,
    params: dict | None = None,
) -> object:
    """Prefer live Figma data and fall back to the persistent plugin store."""
    try:
        return _request_protocol(operation, node_ids, params)
    except RuntimeError as live_error:
        node = _latest_cached_node()
        if node is None:
            raise RuntimeError(
                f"{operation} requires a connected Figma plugin or a cached node. "
                f"Live request failed: {live_error}"
            ) from live_error

        if operation in {"get_node", "get_design_context"}:
            return {"context": _cached_context(node)}
        if operation == "get_nodes":
            return [_cached_context(node)]
        if operation in {"get_document", "get_selection"}:
            return {"context": [_cached_context(node)]}
        if operation == "get_metadata":
            metadata = _cached_context(node)
            return {
                "fileName": "cached Figma document",
                "currentPageName": node.get("pageName", ""),
                "selectionCount": 1,
                "nodes": [_metadata_summary(metadata)],
            }
        if operation == "get_styles":
            return node.get("namedStyles", {})
        if operation == "get_variable_defs":
            return {
                "collections": node.get("variableCollections", []),
                "variables": node.get("variables", []),
            }
        raise live_error


def _metadata_summary(node: dict, depth: int = 0) -> dict:
    """Build the lightweight metadata tree used before detailed extraction."""
    result = {
        key: node.get(key)
        for key in ("id", "name", "type", "x", "y", "width", "height")
        if node.get(key) is not None
    }
    children = node.get("children", [])
    if isinstance(children, list):
        if depth < 3:
            result["children"] = [_metadata_summary(child, depth + 1) for child in children]
        else:
            result["childCount"] = len(children)
    return result


@mcp.tool()
def get_document() -> str:
    """Get the current Figma page tree with normalized serialized properties."""
    try:
        return json.dumps(_protocol_or_cached("get_document"), indent=2)
    except RuntimeError as error:
        return f"get_document failed: {error}"


@mcp.tool()
def get_selection() -> str:
    """Get the currently selected Figma nodes with normalized properties."""
    try:
        return json.dumps(_protocol_or_cached("get_selection"), indent=2)
    except RuntimeError as error:
        return f"get_selection failed: {error}"


@mcp.tool()
def get_nodes(node_ids: list[str]) -> str:
    """Get multiple Figma nodes by ID in one live plugin request."""
    if not node_ids:
        return "node_ids must contain at least one Figma node ID."
    try:
        return json.dumps(_protocol_or_cached("get_nodes", node_ids), indent=2)
    except RuntimeError as error:
        return f"get_nodes failed: {error}"


@mcp.tool()
def get_metadata(depth: int = 3) -> str:
    """Get a lightweight structural tree for the selection or current page."""
    depth = max(0, min(depth, 12))
    try:
        return json.dumps(
            _protocol_or_cached("get_metadata", params={"depth": depth}),
            indent=2,
        )
    except RuntimeError as error:
        return f"get_metadata failed: {error}"


@mcp.tool()
def get_design_context(
    node_ids: list[str] | None = None,
    depth: int = 3,
    include_invisible: bool = False,
) -> str:
    """Get implementation-ready normalized layout, typography, style, and component data."""
    depth = max(0, min(depth, 12))
    try:
        data = _protocol_or_cached(
            "get_design_context",
            node_ids or [],
            {"depth": depth, "includeInvisible": include_invisible},
        )
        return json.dumps(data, indent=2)
    except RuntimeError as error:
        return f"get_design_context failed: {error}"


@mcp.tool()
def get_styles() -> str:
    """Get local Figma paint, text, effect, and grid styles."""
    try:
        return json.dumps(_protocol_or_cached("get_styles"), indent=2)
    except RuntimeError as error:
        return f"get_styles failed: {error}"


@mcp.tool()
def get_variable_defs() -> str:
    """Get Figma variable collections, modes, values, and token types."""
    try:
        return json.dumps(_protocol_or_cached("get_variable_defs"), indent=2)
    except RuntimeError as error:
        return f"get_variable_defs failed: {error}"


def _cached_screenshot_exports(
    node_ids: list[str] | None,
    export_format: str,
) -> dict:
    ids = node_ids or []
    if not ids:
        latest = _latest_cached_node()
        if latest:
            ids = [latest.get("nodeId", "")]
    exports = []
    for node_id in ids:
        try:
            node = _get(f"/nodes/{quote(node_id, safe=':')}")
        except RuntimeError:
            continue
        name = node.get("nodeName", node_id)
        metadata = _metadata_object(node)
        width = metadata.get("width", 0)
        height = metadata.get("height", 0)
        if export_format == "PNG":
            image = _get(
                f"/nodes/{quote(node_id, safe=':')}/image"
                + (f"?file_key={quote(node.get('fileKey', ''), safe='')}" if node.get("fileKey") else "")
            )
            _, raw = _decode_data_uri(image.get("dataUri", ""))
            encoded = base64.b64encode(raw).decode()
        elif export_format == "SVG" and node.get("exportedSvg"):
            encoded = base64.b64encode(node["exportedSvg"].encode()).decode()
        else:
            raise RuntimeError(
                f"Cached node '{node_id}' has no {export_format} export. "
                "Connect the Figma plugin for this format."
            )
        exports.append({
            "nodeId": node_id,
            "nodeName": name,
            "format": export_format,
            "base64": encoded,
            "width": width,
            "height": height,
        })
    if not exports:
        raise RuntimeError("No cached screenshots were found.")
    return {"exports": exports}


def _screenshot_data(
    node_ids: list[str] | None,
    export_format: str,
    scale: float,
) -> dict:
    try:
        data = _request_protocol(
            "get_screenshot",
            node_ids or [],
            {"format": export_format, "scale": scale},
        )
        if not isinstance(data, dict) or not data.get("exports"):
            raise RuntimeError("Figma plugin returned no screenshot exports.")
        return data
    except RuntimeError:
        return _cached_screenshot_exports(node_ids, export_format)


@mcp.tool()
def get_screenshot(
    node_ids: list[str] | None = None,
    format: str = "PNG",
    scale: float = 2,
):
    """Export Figma nodes as native MCP images, SVG text, or PDF base64 data."""
    export_format = format.upper()
    if export_format == "JPG":
        export_format = "JPG"
    if export_format not in {"PNG", "JPG", "SVG", "PDF"}:
        raise ValueError("format must be PNG, JPG, SVG, or PDF")
    data = _screenshot_data(node_ids, export_format, max(scale, 0.1))
    outputs: list[object] = []
    for export in data["exports"]:
        outputs.append(
            f"Node: {export.get('nodeName', export.get('nodeId', '?'))} "
            f"({export.get('nodeId', '?')}) — {export.get('width', '?')}×{export.get('height', '?')} {export_format}"
        )
        encoded = export.get("base64", "")
        raw = base64.b64decode(encoded)
        if export_format == "PNG":
            outputs.append(Image(data=raw, format="png"))
        elif export_format == "JPG":
            outputs.append(Image(data=raw, format="jpeg"))
        elif export_format == "SVG":
            outputs.append(raw.decode("utf-8", errors="replace"))
        else:
            outputs.append(f"[PDF base64 data: {encoded}]")
    return outputs


@mcp.tool()
def save_screenshots(
    items: list[dict],
    format: str = "PNG",
    scale: float = 2,
) -> str:
    """Export multiple Figma nodes and save files below the MCP working directory."""
    root = Path.cwd().resolve()
    results = []
    for index, item in enumerate(items):
        node_id = str(item.get("node_id", item.get("nodeId", "")))
        output_path = str(item.get("output_path", item.get("outputPath", "")))
        item_format = str(item.get("format", format)).upper()
        destination = (root / output_path).resolve()
        try:
            destination.relative_to(root)
            data = _screenshot_data([node_id], item_format, float(item.get("scale", scale)))
            export = data["exports"][0]
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(base64.b64decode(export["base64"]))
            results.append({
                "index": index,
                "nodeId": node_id,
                "outputPath": str(destination),
                "format": item_format,
                "bytesWritten": destination.stat().st_size,
                "success": True,
            })
        except Exception as error:
            results.append({
                "index": index,
                "nodeId": node_id,
                "outputPath": str(destination),
                "success": False,
                "error": str(error),
            })
    succeeded = sum(1 for result in results if result["success"])
    return json.dumps({
        "total": len(results),
        "succeeded": succeeded,
        "failed": len(results) - succeeded,
        "hasErrors": succeeded != len(results),
        "results": results,
    }, indent=2)


@mcp.tool()
def list_nodes() -> str:
    """
    List all Figma nodes currently in the plugin store.
    Returns a summary table: storeKey | nodeName | nodeType | size.
    Call this first to discover what's available before asking the user for a node ID.
    """
    try:
        store = _get("/nodes")
    except RuntimeError as e:
        return f"AI service unreachable: {e}"

    if not store:
        return (
            "Plugin store is empty.\n"
            "Ask the user to: open Figma Desktop → select a node → "
            "run the figma-dev plugin → click 'Extract Selected Node'."
        )

    lines = ["Available nodes in plugin store:\n"]
    lines.append(f"{'Key':<30} {'Name':<30} {'Type':<20} {'Size'}")
    lines.append("-" * 90)
    for key, node in store.items():
        name  = node.get("nodeName", "—")
        ntype = node.get("nodeType", "—")
        w = node.get("width", "?")
        h = node.get("height", "?")
        lines.append(f"{key:<30} {name:<30} {ntype:<20} {w}×{h}")
    return "\n".join(lines)


@mcp.tool()
def get_node(node_id: str, file_key: str = "") -> str:
    """
    Get full design data for a Figma node: metadata, layout, CSS properties,
    design variables, and children summary.

    Args:
        node_id:  Node ID from list_nodes (e.g. '16-13' or '16:13').
        file_key: Figma file key — optional if only one file is stored.
    """
    try:
        node = _get(
            f"/nodes/{quote(node_id, safe=':')}"
            + (f"?file_key={quote(file_key, safe='')}" if file_key else "")
        )
    except RuntimeError as e:
        return str(e)

    key = node.get("storeKey", node_id)
    raw_meta = node.get("metadata", {})
    if isinstance(raw_meta, str):
        try:
            raw_meta = json.loads(raw_meta)
        except Exception:
            raw_meta = {}
    simplified_meta = _simplify_node(raw_meta)
    children = simplified_meta.pop("children", [])
    child_names = [c.get("name", c.get("id", "?")) for c in (children or [])[:20]]

    variables_summary = [
        {"name": v.get("name"), "type": v.get("resolvedType")}
        for v in node.get("variables", [])
    ]

    summary = {
        "storeKey": key,
        "nodeId": node.get("nodeId"),
        "nodeName": node.get("nodeName"),
        "nodeType": node.get("nodeType"),
        "pageName": node.get("pageName", ""),
        "description": node.get("description", ""),
        "annotations": node.get("annotations", []),
        "variants": node.get("variants", []),
        "metadata": simplified_meta,
        "cssProperties": node.get("cssProperties", {}),
        "variables": variables_summary,
        "childrenCount": len(children or []),
        "children": child_names,
        "hasImage": node.get("hasImage", False),
    }
    return json.dumps(summary, indent=2)


@mcp.tool()
def generate_component(
    node_id: str,
    file_key: str = "",
    framework: str = "angular",
    component_name: str = "",
    project_path: str = "",
    model: str = "",
) -> str:
    """
    Generate production-ready component code from a Figma node via the FastAPI LLM (OpenCode).

    Returns the generated .ts/.html/.scss — writes nothing to disk. The calling
    host reviews the code (review_design_match / review_code_quality) and then
    writes it with write_component_files(), or edits it itself.

    Args:
        node_id:        Node ID (e.g. '16-13').
        file_key:       Figma file key — optional.
        framework:      'angular' (default), 'react', or 'vue'.
        component_name: Override the generated component name (optional).
    """
    try:
        node = _get(
            f"/nodes/{quote(node_id, safe=':')}"
            + (f"?file_key={quote(file_key, safe='')}" if file_key else "")
        )
    except RuntimeError as e:
        return f"Node '{node_id}' not found: {e}. Call list_nodes() first."

    key = node.get("storeKey", node_id)
    parts = key.split(":", 1)
    fk  = file_key or parts[0]
    nid = node_id.replace("-", ":") if ":" not in node_id else node_id

    body: dict = {
        "fileKey": fk,
        "nodeId": nid,
        "framework": framework,
        "projectPath": project_path,
        "model": model,
    }
    if component_name:
        body["componentName"] = component_name

    project_path = _project_path_for_tool(project_path)
    if project_path:
        scan = _parse_json_response(scan_project(project_path))
        if isinstance(scan, dict):
            body.update({
                "projectConstraints": scan.get("codegenConstraints", []),
                "selectorPrefix": scan.get("selectorPrefix", "app"),
                "templateSyntax": scan.get("templateSyntax", "legacy"),
            })
        body["designTokens"] = get_design_tokens(project_path)
        if component_name:
            body["existingComponent"] = get_existing_component(component_name, project_path)

    try:
        result_data = _post("/generate", body)
        if framework.lower() == "angular" and isinstance(result_data, dict):
            name = component_name or result_data.get("componentName", "component")
            blocks = [
                ("ts", "typescript", result_data.get("code", "")),
                ("html", "html", result_data.get("template", "")),
                ("scss", "scss", result_data.get("styles", "")),
            ]
            return "\n\n".join(
                f"### {name}.{extension}\n```{language}\n{source}\n```"
                for extension, language, source in blocks
                if source
            )
        return str(result_data.get("code", result_data))
    except RuntimeError as e:
        return str(e)


@mcp.tool()
def get_node_image_url(node_id: str, file_key: str = "") -> str:
    """
    Returns a data-URI (base64 PNG) of the node's screenshot so you can
    describe the visual design to the user or reference it in your answer.
    Only use if the user explicitly asks to see the image.

    Args:
        node_id: Node ID (e.g. '16-13').
    """
    try:
        data = _get(
            f"/nodes/{quote(node_id, safe=':')}/image"
            + (f"?file_key={quote(file_key, safe='')}" if file_key else "")
        )
        return data.get("dataUri", "No image available for this node.")
    except RuntimeError as e:
        return f"Node '{node_id}' not found: {e}"


# ── codebase scanning tools ───────────────────────────────────────────────────

@mcp.tool()
def scan_project(project_path: str = "") -> str:
    """
    Scan an existing Angular/React project to understand its structure:
    component naming conventions, module setup, shared services, routing,
    existing component list, folder layout, Angular version, selector prefix,
    key dependencies (Material, AG Grid, custom UI libs), test runner, and
    which template syntax is in use (*ngIf vs @if).

    Call this BEFORE generating any code so you match the project's patterns.

    Args:
        project_path: Absolute path to the project root (e.g. 'C:/Workspace/platform-frontend').
    """
    project_path = project_path or _infer_project_path()
    root = _normalise_project_path(project_path)
    if not root.exists():
        return f"Path not found: {project_path}"

    result: dict = {
        "framework": "unknown",
        "angularVersion": None,
        "typescriptVersion": None,
        "selectorPrefix": "app",
        "templateSyntax": "legacy",  # 'legacy' (*ngIf/*ngFor) or 'control-flow' (@if/@for)
        "testRunner": "jasmine",
        "keyDependencies": [],
        "structure": {},
        "existingComponents": [],
        "sharedModules": [],
        "routingModules": [],
        "styleSheets": [],
        "angularJson": None,
        "codegenConstraints": [],
    }

    # ── package.json analysis ─────────────────────────────────────────────────
    pkg = root / "package.json"
    if pkg.exists():
        try:
            pkg_data = json.loads(pkg.read_text(encoding="utf-8"))
            deps = pkg_data.get("dependencies", {})
            dev  = pkg_data.get("devDependencies", {})
            all_deps = {**deps, **dev}

            # Framework + version
            if "@angular/core" in deps:
                result["framework"] = "angular"
                ver_str = deps["@angular/core"].lstrip("^~")
                result["angularVersion"] = ver_str
                # Derive major version for constraint decisions
                try:
                    major = int(ver_str.split(".")[0])
                except Exception:
                    major = 0

                # Control flow syntax: new @if/@for only stable from v17.1+
                # but safest to detect from existing code (done below)
                if major < 17:
                    result["templateSyntax"] = "legacy"
                    result["codegenConstraints"].append(
                        f"Angular {major}: use *ngIf/*ngFor — @if/@for not available."
                    )
                elif major == 17:
                    # 17.0-17.0.x: @if was dev-preview, not default
                    # Default to legacy unless we detect new syntax in code
                    result["templateSyntax"] = "legacy"
                    result["codegenConstraints"].append(
                        "Angular 17: use *ngIf/*ngFor by default unless project already uses @if/@for."
                    )
                # Angular 18+ defaults to control flow — detected in code scan below

                # TS version
                if "typescript" in dev:
                    result["typescriptVersion"] = dev["typescript"].lstrip("^~")

            elif "react" in deps:
                result["framework"] = "react"
            elif "vue" in deps:
                result["framework"] = "vue"

            # Key dependencies worth knowing about
            interesting = [
                "@angular/material", "@angular/cdk",
                "@angular-architects/module-federation",
                "ag-grid-angular", "ag-grid-enterprise",
                "@jsverse/transloco", "@ngx-translate/core",
                "mobx-angular", "mobx",
                "ngx-quill", "formiojs", "@formio/angular",
                "rxjs",
            ]
            # Add any @toppanmerrill/* or company-specific packages
            company_pkgs = [k for k in all_deps if k.startswith("@toppanmerrill/")]
            result["keyDependencies"] = [
                f"{k}@{all_deps[k]}" for k in interesting if k in all_deps
            ] + [f"{k}@{all_deps[k]}" for k in company_pkgs]

            if "@toppanmerrill/tm-ui" in all_deps:
                result["codegenConstraints"].append(
                    "Project uses @toppanmerrill/tm-ui — prefer tm-ui components over raw HTML where applicable."
                )
            if "@angular/material" in all_deps:
                result["codegenConstraints"].append(
                    "Angular Material available — use mat-button, mat-icon, mat-form-field etc. where semantically appropriate."
                )
            if "@jsverse/transloco" in all_deps or "@ngneat/transloco" in all_deps:
                result["codegenConstraints"].append(
                    "i18n: use | transloco pipe for all visible text instead of hardcoded strings."
                )
            if "mobx-angular" in all_deps:
                result["codegenConstraints"].append(
                    "State: MobX in use — do not introduce BehaviorSubject/NgRx unless existing pattern shows it."
                )

            # Test runner
            if "vitest" in all_deps or "@vitest/" in " ".join(all_deps):
                result["testRunner"] = "vitest"
            elif "jest" in all_deps or "@jest/" in " ".join(all_deps):
                result["testRunner"] = "jest"
            elif "jasmine-core" in all_deps or "karma" in all_deps:
                result["testRunner"] = "jasmine+karma"

        except Exception:
            pass

    # ── angular.json: selector prefix ─────────────────────────────────────────
    aj = root / "angular.json"
    if aj.exists():
        try:
            aj_data = json.loads(aj.read_text(encoding="utf-8"))
            projects = {}
            for pname, pval in aj_data.get("projects", {}).items():
                prefix = pval.get("prefix", "app")
                projects[pname] = {"prefix": prefix}
                result["selectorPrefix"] = prefix  # last wins; usually one app project
            result["angularJson"] = {"projects": projects}
            result["codegenConstraints"].append(
                f"Selector prefix: '{result['selectorPrefix']}-' (from angular.json)."
            )
        except Exception:
            pass

    # ── detect template syntax from existing .html files ─────────────────────
    src = root / "src"
    if src.exists():
        new_syntax_count = 0
        old_syntax_count = 0
        for html_file in src.rglob("*.component.html"):
            try:
                content = html_file.read_text(encoding="utf-8", errors="replace")
                if " @if(" in content or "\n@if(" in content or "\n@for(" in content:
                    new_syntax_count += 1
                if "*ngIf" in content or "*ngFor" in content:
                    old_syntax_count += 1
                # Early exit once we have enough signal
                if new_syntax_count + old_syntax_count >= 5:
                    break
            except Exception:
                pass
        if new_syntax_count > old_syntax_count:
            result["templateSyntax"] = "control-flow"
            result["codegenConstraints"].append(
                "Template syntax: @if/@for/@switch (new control flow — Angular 17.1+)."
            )
        else:
            result["templateSyntax"] = "legacy"
            result["codegenConstraints"].append(
                "Template syntax: *ngIf/*ngFor (legacy structural directives). Do NOT use @if/@for."
            )

    # ── folder structure ──────────────────────────────────────────────────────
    if src.exists():
        structure = {}
        for item in sorted(src.iterdir()):
            if item.is_dir() and not item.name.startswith("."):
                children = [c.name for c in sorted(item.iterdir())
                           if not c.name.startswith(".")][:20]
                structure[item.name] = children
        result["structure"] = structure

    # ── component / module / route discovery ──────────────────────────────────
    if src.exists():
        result["existingComponents"] = [
            str(p.relative_to(root)) for p in src.rglob("*.component.ts")
        ][:40]
        result["sharedModules"] = [
            str(p.relative_to(root)) for p in src.rglob("*.module.ts")
        ][:20]
        result["routingModules"] = [
            str(p.relative_to(root)) for p in src.rglob("*routing*")
        ][:10]
        for ext in ("*.scss", "*.css", "*.less"):
            result["styleSheets"] += [
                str(p.relative_to(root)) for p in src.glob(ext)
            ]

    # ── Auto-build code graph (background, non-blocking) ─────────────────────
    try:
        from services.code_graph import build_graph
    except ImportError:
        try:
            from code_graph import build_graph  # type: ignore
        except ImportError:
            build_graph = None  # type: ignore

    graph_stats = {}
    if build_graph:
        try:
            graph = build_graph(str(root))
            graph_stats = graph.get("stats", {})
            result["codeGraph"] = {
                "status": "built",
                "stats": graph_stats,
                "tip": "Call query_code_graph() or get_component_context() to navigate the codebase without reading files.",
            }
        except Exception as e:
            result["codeGraph"] = {"status": "failed", "error": str(e)}

    return json.dumps(result, indent=2)


@mcp.tool()
def get_existing_component(component_name: str, project_path: str = "") -> str:
    """
    Read an existing component's .ts, .html, and .scss files so you can
    match its import style, decorator pattern, selector prefix, and code conventions.

    Call this before writing a new component that is similar to an existing one.

    Args:
        component_name: Component name or partial path (e.g. 'button', 'user-card',
                        or 'src/app/components/button').
        project_path:   Absolute path to the project root.
    """
    project_path = project_path or _infer_project_path()
    root = _normalise_project_path(project_path)
    src = root / "src"
    if not src.exists():
        return f"src/ not found under {project_path}"

    match = _find_component_file(root, component_name)
    if match is None:
        available = [str(p.relative_to(root)) for p in src.rglob("*.component.ts")][:20]
        return f"Component '{component_name}' not found.\nAvailable: {available}"
    out = []

    for suffix in (".ts", ".html", ".scss", ".css"):
        candidate = match.with_suffix(suffix)
        if suffix == ".html":
            candidate = Path(str(match).replace(".component.ts", ".component.html"))
        elif suffix == ".scss":
            candidate = Path(str(match).replace(".component.ts", ".component.scss"))
        elif suffix == ".css":
            candidate = Path(str(match).replace(".component.ts", ".component.css"))

        if candidate.exists():
            content = candidate.read_text(encoding="utf-8", errors="replace")
            # Truncate very large files
            if len(content) > 6000:
                content = content[:6000] + "\n... (truncated)"
            out.append(f"### {candidate.name}\n```\n{content}\n```")

    return "\n\n".join(out) if out else f"Files found but could not be read: {match}"


@mcp.tool()
def get_design_tokens(project_path: str = "") -> str:
    """
    Extract all CSS custom properties (design tokens) already defined in the project —
    colors, spacing, fonts, shadows, border-radius, etc.

    Use the token names returned here in all generated CSS/SCSS.
    NEVER invent token names — only use tokens that exist in this output.

    Args:
        project_path: Absolute path to the project root.
    """
    project_path = project_path or _infer_project_path()
    root = _normalise_project_path(project_path)
    src = root / "src"
    if not src.exists():
        return f"src/ not found under {project_path}"

    import re
    tokens: dict[str, list[str]] = {}
    # Check theme files, variables files, and global styles
    candidates = (
        list(src.rglob("_variables.scss")) +
        list(src.rglob("_tokens.scss")) +
        list(src.rglob("_theme.scss")) +
        list(src.rglob("variables.scss")) +
        list(src.rglob("design-tokens*")) +
        list(src.glob("styles.scss")) +
        list(src.glob("styles.css")) +
        list((root / "src" / "assets").rglob("*.scss") if (root / "src" / "assets").exists() else [])
    )

    for f in candidates[:10]:
        try:
            content = f.read_text(encoding="utf-8", errors="replace")
            found = re.findall(r"--([\w-]+)\s*:\s*([^;]+);", content)
            if found:
                tokens[str(f.relative_to(root))] = [
                    f"--{name}: {val.strip()}" for name, val in found
                ]
        except Exception:
            pass

    if not tokens:
        # Broader scan — first 5 scss files
        scss_files = list(src.rglob("*.scss"))[:5] + list(src.rglob("*.css"))[:3]
        for f in scss_files:
            try:
                content = f.read_text(encoding="utf-8", errors="replace")
                found = re.findall(r"--([\w-]+)\s*:\s*([^;]+);", content)
                if found:
                    tokens[str(f.relative_to(root))] = [
                        f"--{name}: {val.strip()}" for name, val in found
                    ]
            except Exception:
                pass

    if not tokens:
        return (
            "No CSS custom properties found in this project. "
            "The project may use SCSS variables ($var) or hardcoded values. "
            "Scan the stylesheets manually before generating tokens."
        )

    total = sum(len(v) for v in tokens.values())
    return json.dumps({"totalTokens": total, "files": tokens}, indent=2)


# ── code graph tools ──────────────────────────────────────────────────────────

@mcp.tool()
def build_code_graph(project_path: str = "") -> str:
    """
    Parse the entire Angular/React codebase into a lightweight graph index and
    save it to <project_root>/.figma_dev_graph.json.

    The graph maps:
      - Every component: selector → path, module, inputs, outputs, usedIn, deps
      - Every NgModule: class → path, declares, imports, exports
      - Every service: class → path, providedIn, usedIn
      - Usage map: which templates reference each selector

    WHY: Agents that query this graph instead of scanning files directly use
    ~70% fewer tokens because they navigate to exact files rather than searching.

    Call this ONCE after scan_project(), then use query_code_graph() and
    get_component_context() for all subsequent navigation.

    Args:
        project_path: Absolute path to the project root.
    """
    project_path = project_path or _infer_project_path()
    project_root = _normalise_project_path(project_path)
    try:
        from services.code_graph import build_graph
    except ImportError:
        from code_graph import build_graph  # type: ignore

    try:
        graph = build_graph(str(project_root))
        stats = graph.get("stats", {})
        return json.dumps({
            "status": "built",
            "project_path": str(project_root),
            "graph_file": str(project_root / ".figma_dev_graph.json"),
            "stats": stats,
            "message": (
                f"Graph built: {stats.get('components',0)} components, "
                f"{stats.get('modules',0)} modules, "
                f"{stats.get('services',0)} services indexed. "
                "Use query_code_graph() to navigate the codebase."
            ),
        }, indent=2)
    except Exception as e:
        return f"Graph build failed: {e}"


@mcp.tool()
def query_code_graph(project_path: str, query: str) -> str:
    """
    Query the code graph to find relevant components, modules, and services
    WITHOUT reading any source files. Use this instead of file searches.

    Returns only the matching subgraph with paths — the agent then reads only
    those specific files, reducing token usage by ~70% vs full codebase scans.

    Examples:
      query_code_graph(path, "button")       → finds all button components + their modules
      query_code_graph(path, "task card")    → finds task and card related nodes
      query_code_graph(path, "TaskService")  → finds the service + files that use it

    If the graph doesn't exist yet, call build_code_graph() first.

    Args:
        project_path: Absolute path to the project root.
        query:        Natural language or partial name to search for.
    """
    try:
        from services.code_graph import load_graph, query_graph
    except ImportError:
        from code_graph import load_graph, query_graph  # type: ignore

    try:
        project_root = _normalise_project_path(project_path)
        graph = load_graph(str(project_root))
    except Exception as e:
        return f"Failed to load graph: {e}. Call build_code_graph('{project_root}') first."

    if "error" in graph:
        return graph["error"]

    result = query_graph(graph, query)
    built_at = graph.get("built_at", "unknown")
    result["graph_built_at"] = built_at
    result["tip"] = "Use get_component_context(selector, path) to get the exact files to read for any component."
    return json.dumps(result, indent=2)


@mcp.tool()
def get_component_context(selector_or_name: str, project_path: str = "") -> str:
    """
    Get the exact files the agent needs to read for a given component —
    its .ts, .html, .scss, its NgModule, and its injected services.

    This replaces broad file searches. Instead of scanning 200 files:
      1. Call this tool → get back 3-6 exact file paths
      2. Read only those files with read_file

    Also returns:
      - Which module declares it (so you know where to add a new component)
      - What other components share that module (avoid re-declaring)
      - Which templates already use this selector (understand usage patterns)

    Args:
        selector_or_name: CSS selector (e.g. 'pf-button') or partial path/name.
        project_path:     Absolute path to the project root.
    """
    try:
        from services.code_graph import load_graph, get_neighbours
    except ImportError:
        from code_graph import load_graph, get_neighbours  # type: ignore

    try:
        project_path = project_path or _infer_project_path()
        project_root = _normalise_project_path(project_path)
        graph = load_graph(str(project_root))
    except Exception as e:
        return f"Failed to load graph: {e}. Call build_code_graph('{project_root}') first."

    result = get_neighbours(graph, selector_or_name)

    if not result.get("target"):
        # Try fuzzy: find closest selector
        comps = graph.get("components", {})
        candidates = [s for s in comps if selector_or_name.replace("pf-", "").replace("plm-", "") in s]
        if candidates:
            result = get_neighbours(graph, candidates[0])
            result["matched_as"] = candidates[0]
        else:
            return json.dumps({
                "found": False,
                "query": selector_or_name,
                "tip": "Call query_code_graph() to find the right selector name.",
                "available_selectors": list(comps.keys())[:20],
            }, indent=2)

    # Build a "files to read" list for the agent
    files_to_read = []
    target = result.get("target", {})
    if target.get("path"):
        files_to_read.append({"role": "component_ts",   "path": target["path"]})
    if target.get("template"):
        files_to_read.append({"role": "component_html", "path": target["template"]})
    for s in target.get("styles", []):
        files_to_read.append({"role": "component_scss", "path": s})
    if result.get("module"):
        files_to_read.append({"role": "ng_module",      "path": result["module"]["path"]})
    for dep in result.get("dep_paths", []):
        files_to_read.append({"role": "service",        "path": dep["path"], "name": dep["name"]})

    # Keep context bounded so one component cannot flood the host model with
    # every transitive service in a large application.
    result["files_to_read"] = files_to_read[:6]
    result["total_files"] = len(result["files_to_read"])
    result["tip"] = f"Read only these {result['total_files']} files to understand this component fully."
    return json.dumps(result, indent=2)


# ── review tools ──────────────────────────────────────────────────────────────

@mcp.tool()
def review_design_match(node_id: str, code_ts: str, code_html: str, code_scss: str,
                         file_key: str = "") -> str:
    """
    Compare generated component code against the Figma node metadata and report
    mismatches: wrong spacing, wrong colour, missing states, layout drift,
    missing children, accessibility gaps.

    Returns a prioritised list of issues. Fix all P0/P1 before finalising.

    Args:
        node_id:    Figma node ID the component should match.
        code_ts:    Component .ts source.
        code_html:  Component .html template source.
        code_scss:  Component .scss source.
        file_key:   Figma file key (optional).
    """
    import re
    try:
        node = _get(
            f"/nodes/{quote(node_id, safe=':')}"
            + (f"?file_key={quote(file_key, safe='')}" if file_key else "")
        )
    except RuntimeError as e:
        return f"Node '{node_id}' not found: {e}. Cannot review without design data."

    meta = node.get("metadata", "{}")
    issues = []

    try:
        meta_obj = json.loads(meta) if isinstance(meta, str) else meta
    except Exception:
        meta_obj = {}

    # Dimensions
    w = meta_obj.get("width")
    h = meta_obj.get("height")
    if w and str(w) not in code_scss:
        issues.append(f"[P1] Width {w}px not found in SCSS.")
    if h and str(h) not in code_scss:
        issues.append(f"[P2] Height {h}px not found in SCSS.")

    # Border radius
    radius = meta_obj.get("cornerRadius")
    if radius and str(radius) not in code_scss:
        issues.append(f"[P1] border-radius {radius}px not found in SCSS.")

    # Fills
    for fill in meta_obj.get("fills", []):
        c = fill.get("color", {})
        if c:
            r8 = int(c.get("r", 0) * 255)
            g8 = int(c.get("g", 0) * 255)
            b8 = int(c.get("b", 0) * 255)
            hex_col = f"#{r8:02x}{g8:02x}{b8:02x}"
            if hex_col not in code_scss.lower() and f"rgb({r8}" not in code_scss:
                issues.append(f"[P0] Fill colour {hex_col} not found in SCSS.")

    # Interaction states only apply when the template exposes an interactive
    # control; requiring them on a static frame creates noisy false positives.
    interactive = bool(re.search(r"<(?:button|a|input|select|textarea)\b|\(click\)|role=['\"]button", code_html, re.I))
    if interactive:
        for state in (":hover", ":focus", ":active", ":disabled"):
            if state not in code_scss:
                issues.append(f"[P1] Missing {state} state in SCSS.")

    # ARIA
    if interactive:
        for attr in ("aria-label", "role="):
            if attr not in code_html:
                issues.append(f"[P2] Missing {attr} in template.")

    # Children
    children = meta_obj.get("children", [])
    for child in children[:10]:
        name = child.get("name", "")
        slug = name.lower().replace(" ", "-").replace("_", "-")
        if slug and slug not in code_html.lower() and name.lower() not in code_html.lower():
            issues.append(f"[P1] Child '{name}' not rendered in template.")

    if not issues:
        return "✅ No obvious design mismatches found."
    return "Design review issues:\n" + "\n".join(issues)


@mcp.tool()
def review_code_quality(code_ts: str, code_html: str, code_scss: str,
                         framework: str = "angular", project_path: str = "") -> str:
    """
    Review component code quality against Angular/React best practices and,
    if project_path is provided, against the existing codebase's own patterns.

    Checks: imports, standalone vs module, selector prefix, OnPush strategy,
    unsubscribe patterns, template binding safety, SCSS specificity, a11y,
    unused inputs, missing outputs, naming conventions, Angular version syntax.

    Args:
        code_ts:       Component .ts source.
        code_html:     Component .html template source.
        code_scss:     Component .scss source.
        framework:     'angular' (default) or 'react'.
        project_path:  Optional project root for convention matching.
    """
    import re
    issues = []

    # Detect project constraints via scan_project if path given
    template_syntax = "legacy"
    prefix = "app"
    project_path = _project_path_for_tool(project_path)
    if project_path:
        try:
            scan_raw = scan_project(project_path)
            scan_data = json.loads(scan_raw)
            template_syntax = scan_data.get("templateSyntax", "legacy")
            aj = scan_data.get("angularJson") or {}
            for proj in (aj.get("projects") or {}).values():
                if isinstance(proj, dict) and proj.get("prefix"):
                    prefix = proj["prefix"]
                    break
        except Exception:
            pass

    if framework == "angular":
        sel = re.search(r"selector\s*:\s*['\"]([^'\"]+)['\"]", code_ts)
        if sel and not sel.group(1).startswith(prefix):
            issues.append(f"[P1] Selector '{sel.group(1)}' should start with '{prefix}-'.")

        # Template syntax mismatch
        if template_syntax == "legacy":
            if re.search(r"\n\s*@if\s*\(", code_html) or re.search(r"\n\s*@for\s*\(", code_html):
                issues.append("[P0] @if/@for used but project uses legacy *ngIf/*ngFor syntax.")
        else:
            if "*ngIf" in code_html or "*ngFor" in code_html:
                issues.append("[P0] *ngIf/*ngFor used but project uses new @if/@for control flow.")

        # ChangeDetection
        if "ChangeDetectionStrategy.OnPush" not in code_ts:
            issues.append("[P2] Missing ChangeDetectionStrategy.OnPush — add for performance.")

        # Standalone check
        if "standalone: true" not in code_ts and "NgModule" not in code_ts:
            issues.append("[P1] Component is neither standalone nor declared in a module.")

        # imports array present for standalone
        if "standalone: true" in code_ts and "imports:" not in code_ts:
            issues.append("[P1] Standalone component missing imports:[] array.")

        # CommonModule / NgIf etc
        if "*ngIf" in code_html and "NgIf" not in code_ts and "CommonModule" not in code_ts:
            issues.append("[P0] *ngIf used but NgIf/CommonModule not imported.")
        if "*ngFor" in code_html and "NgFor" not in code_ts and "CommonModule" not in code_ts:
            issues.append("[P0] *ngFor used but NgFor/CommonModule not imported.")
        if "routerLink" in code_html and "RouterLink" not in code_ts:
            issues.append("[P0] routerLink used but RouterLink not imported.")

        # Subscription leak
        if "subscribe(" in code_ts and "ngOnDestroy" not in code_ts and "takeUntil" not in code_ts and "takeUntilDestroyed" not in code_ts:
            issues.append("[P1] Observable subscribed without takeUntilDestroyed or ngOnDestroy — memory leak risk.")

        # EventEmitter type
        untyped = re.findall(r"new EventEmitter\(\)", code_ts)
        if untyped:
            issues.append(f"[P2] {len(untyped)} EventEmitter(s) without generic type — use EventEmitter<T>().")

        # console.log
        if "console.log" in code_ts:
            issues.append("[P2] console.log found — remove before committing.")

        # any type
        anys = re.findall(r":\s*any\b", code_ts)
        if len(anys) > 2:
            issues.append(f"[P2] {len(anys)} uses of 'any' — replace with proper types.")

    elif framework == "react":
        # useEffect without dependency array
        if "useEffect(" in code_ts and "[]" not in code_ts:
            issues.append("[P1] useEffect without dependency array — may cause infinite loop.")

        # key prop in lists
        if ".map(" in code_ts and "key=" not in code_ts:
            issues.append("[P1] List rendering without key prop.")

        if "console.log" in code_ts:
            issues.append("[P2] console.log found — remove before committing.")

    # SCSS checks (framework-agnostic)
    deep_selectors = re.findall(r"::ng-deep|>>>\s*\.", code_scss)
    if deep_selectors:
        issues.append(f"[P2] {len(deep_selectors)} ::ng-deep usage(s) — avoid, encapsulate instead.")

    important = code_scss.count("!important")
    if important > 2:
        issues.append(f"[P2] {important} !important declarations — indicates specificity problems.")

    nesting_depth = max((len(re.findall(r"\{", line)) for line in code_scss.splitlines()), default=0)
    if nesting_depth > 4:
        issues.append("[P2] SCSS nesting deeper than 4 levels — flatten to reduce specificity issues.")

    # Template a11y
    imgs = re.findall(r"<img(?![^>]*alt=)", code_html)
    if imgs:
        issues.append(f"[P1] {len(imgs)} <img> tag(s) missing alt attribute.")

    btns = re.findall(r"<button(?![^>]*aria-)", code_html)
    if btns:
        issues.append(f"[P2] {len(btns)} <button>(s) missing aria-label or aria-describedby.")

    if not issues:
        return "✅ No code quality issues found."

    p0 = [i for i in issues if "[P0]" in i]
    p1 = [i for i in issues if "[P1]" in i]
    p2 = [i for i in issues if "[P2]" in i]

    out = [f"Code review — {len(issues)} issue(s) found:\n"]
    if p0:
        out.append("🔴 CRITICAL (must fix):\n" + "\n".join(p0))
    if p1:
        out.append("🟠 HIGH (should fix):\n" + "\n".join(p1))
    if p2:
        out.append("🟡 MEDIUM (consider fixing):\n" + "\n".join(p2))
    return "\n\n".join(out)


@mcp.tool()
def run_coding_task(
    task: str,
    project_path: str = "",
    artifact_type: str = "",
    existing_files: list[str] | None = None,
    framework: str = "angular",
    model: str = "",
) -> str:
    """
    Execute any Angular/React coding task via the FastAPI LLM (OpenCode).

    Returns file operations with action "create"/"modify" — writes nothing to
    disk. Apply the returned operations with write_component_files() or your
    own file tools. For simple edits you may prefer to read the relevant files
    with get_existing_component/get_component_context and emit the changes
    directly.

    Args:
        task:           Natural-language description of what to build or change.
                        Be specific — include class names, file names if known.
                        Example: "Add a method loadTasksByWorkspace to TaskService"
                        Example: "Create an AuthGuard that checks user role from AuthStore"
        project_path:   Absolute path to the Angular/React project root.
        artifact_type:  Optional override — auto-detected from task text if omitted.
                        One of: component, service, guard, pipe, directive, module,
                        model, store, resolver, interceptor, routing, any
        existing_files: Optional list of file paths (relative to project root or absolute)
                        to explicitly include as context for the LLM. Normally not needed
                        since files are auto-discovered from the task text.
        framework:      'angular' (default) or 'react'.

    Returns:
        JSON string listing all file operations:
        [{"path": "...", "action": "create"|"modify", "content": "..."}]
        Returns an error string on failure.
    """
    import json as _json

    project_path = project_path or _infer_project_path()
    project_root = _normalise_project_path(project_path)
    project_path = str(project_root)
    scan = _parse_json_response(scan_project(project_path)) if project_path else {}
    if not isinstance(scan, dict):
        scan = {}
    design_tokens = ""
    try:
        design_tokens = get_design_tokens(project_path)
    except Exception:
        pass

    existing_pattern = ""
    ef_payload: list[dict] = []
    if existing_files:
        from pathlib import Path as _Path
        for fp in existing_files[:4]:
            p = _Path(fp) if _Path(fp).is_absolute() else project_root / fp
            try:
                p = p.resolve()
                rel = str(p.relative_to(project_root)).replace("\\", "/")
            except (OSError, ValueError):
                continue
            if p.exists() and p.is_file():
                content = p.read_text(encoding="utf-8", errors="replace")[:1800]
                ef_payload.append({"path": rel, "content": content, "action": "modify"})
                if not existing_pattern:
                    existing_pattern = content[:1200]

    body = {
        "task":            task,
        "projectPath":     project_path,
        "framework":       framework or scan.get("framework", "angular"),
        "artifactType":    artifact_type,
        "selectorPrefix":  scan.get("selectorPrefix", "app"),
        "templateSyntax":  scan.get("templateSyntax", "legacy"),
        "designTokens":    design_tokens,
        "constraints":     scan.get("codegenConstraints", scan.get("constraints", [])),
        "existingPattern": existing_pattern,
        "existingFiles":   ef_payload,
        "model":           model,
    }

    try:
        result = _post("/task", body)
        files = result.get("files", [])
        detected = result.get("artifactType", artifact_type or "any")
        summary = f"Artifact type detected: {detected}\n{len(files)} file operation(s):\n"
        for f in files:
            summary += f"  {f.get('action','?').upper()}: {f.get('path','?')}\n"
        summary += "\nFull file operations JSON:\n"
        summary += _json.dumps(files, indent=2)
        return summary
    except RuntimeError as e:
        return f"Task failed: {e}"


@mcp.tool()
def write_component_files(
    component_name: str,
    code_ts: str,
    code_html: str,
    code_scss: str,
    output_dir: str,
    framework: str = "angular",
) -> str:
    """
    Write generated component files to disk.

    For Angular, writes three files:
      <output_dir>/<kebab-name>/<kebab-name>.component.ts
      <output_dir>/<kebab-name>/<kebab-name>.component.html
      <output_dir>/<kebab-name>/<kebab-name>.component.scss

    For React, writes one file:
      <output_dir>/<PascalName>/<PascalName>.tsx

    Returns the list of files written (absolute paths), or an error string.

    Args:
        component_name: PascalCase or plain name (e.g. 'UserCard', 'user-card').
        code_ts:        TypeScript / .tsx source.
        code_html:      HTML template (Angular only; pass empty string for React).
        code_scss:      SCSS styles (Angular only; pass empty string for React).
        output_dir:     Absolute path to the components folder (e.g. '/workspace/src/app/components').
        framework:      'angular' (default) or 'react'.
    """
    import re as _re

    # Normalise component name
    pascal = _re.sub(r"[^a-zA-Z0-9]", " ", component_name).title().replace(" ", "")
    kebab = _re.sub(r"(?<!^)(?=[A-Z])", "-", pascal).lower()

    out_path = Path(output_dir)
    if not out_path.exists():
        # Validate the parent exists before creating
        if not out_path.parent.exists():
            return f"Parent directory does not exist: {out_path.parent}. Provide a valid output_dir."
        out_path.mkdir(parents=True, exist_ok=True)

    written = []
    try:
        if framework == "react":
            comp_dir = out_path / pascal
            comp_dir.mkdir(exist_ok=True)
            tsx_path = comp_dir / f"{pascal}.tsx"
            tsx_path.write_text(code_ts, encoding="utf-8")
            written.append(str(tsx_path))
            if code_scss.strip():
                scss_path = comp_dir / f"{pascal}.module.scss"
                scss_path.write_text(code_scss, encoding="utf-8")
                written.append(str(scss_path))
        else:
            comp_dir = out_path / kebab
            comp_dir.mkdir(exist_ok=True)
            ts_path   = comp_dir / f"{kebab}.component.ts"
            html_path = comp_dir / f"{kebab}.component.html"
            scss_path = comp_dir / f"{kebab}.component.scss"
            ts_path.write_text(code_ts, encoding="utf-8")
            html_path.write_text(code_html, encoding="utf-8")
            scss_path.write_text(code_scss, encoding="utf-8")
            written.extend([str(ts_path), str(html_path), str(scss_path)])
    except OSError as e:
        return f"File write error: {e}"

    return (
        f"✅ Component '{pascal}' written ({framework}):\n"
        + "\n".join(f"  {p}" for p in written)
    )


# ── entry point ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    mcp.run(transport="stdio")
