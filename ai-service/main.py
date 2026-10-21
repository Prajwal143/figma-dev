from contextlib import asynccontextmanager
from pathlib import Path
from dotenv import load_dotenv
import asyncio
import json
import re
import logging
import uuid
import os

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("figma-dev")

load_dotenv(Path(__file__).parent / ".env")

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from services.llm import LLMService, available_models, configured_model, opencode_is_available
from services.rag import RAGService
from services.framework_detector import detect_framework
from services.import_fixer import fix_imports
from services.figma_css import build_scss, build_html_skeleton

# ── Plugin data store — keyed by "fileKey:nodeId" ─────────────────────────────
# Populated by the Figma plugin over WebSocket; persisted to disk so server
# restarts don't wipe previously extracted nodes.
_STORE_PATH = Path(__file__).parent / ".plugin_store.json"
_plugin_store: dict[str, dict] = {}
_ws_client: WebSocket | None = None
_pending_requests: dict[str, asyncio.Future] = {}


def _load_store() -> None:
    if _STORE_PATH.exists():
        try:
            _plugin_store.update(json.loads(_STORE_PATH.read_text(encoding="utf-8")))
        except Exception:
            pass


def _save_store() -> None:
    _STORE_PATH.write_text(json.dumps(_plugin_store), encoding="utf-8")


def _store_key(file_key: str, node_id: str) -> str:
    return f"{file_key}:{node_id.replace('-', ':')}"


def _normalise_node_id(node_id: str) -> str:
    return str(node_id).replace("-", ":").lower()


def _find_stored_node(node_id: str, file_key: str = "") -> tuple[str | None, dict | None]:
    """Find a node, preferring the requested Figma file when provided."""
    normalised = _normalise_node_id(node_id)
    if file_key:
        exact_key = _store_key(file_key, node_id)
        exact = _plugin_store.get(exact_key)
        if exact is not None:
            return exact_key, exact

        # Desktop plugin payloads can use "unknown" when Figma does not expose
        # a file key. Prefer that cache over a REST request for a URL node.
        unknown_key = _store_key("unknown", node_id)
        unknown = _plugin_store.get(unknown_key)
        if unknown is not None:
            return unknown_key, unknown

    for key, node in _plugin_store.items():
        key_file, _, key_node = key.partition(":")
        if file_key and key_file not in {file_key, "unknown"}:
            continue
        if _normalise_node_id(key_node) == normalised:
            return key, node
        if _normalise_node_id(node.get("nodeId", "")) == normalised:
            return key, node

    return None, None


def _resolve_node(file_key: str, node_id: str) -> dict:
    """Resolve a node from the locally persisted Figma plugin store."""
    _, plugin_data = _find_stored_node(node_id, file_key)
    if plugin_data:
        return plugin_data
    raise RuntimeError(
        f"Node '{node_id}' is not in the local plugin store. "
        "Open Figma Desktop, run the figma-dev plugin, select the node, "
        "and extract it before retrying."
    )


# ── Singletons ────────────────────────────────────────────────────────────────
llm_svc: LLMService
rag_svc: RAGService


@asynccontextmanager
async def lifespan(app: FastAPI):
    global llm_svc, rag_svc
    _load_store()
    llm_svc = LLMService()
    rag_svc = RAGService()
    yield


app = FastAPI(title="Figma AI Service", version="2.2.0", lifespan=lifespan)

# ── Helpers ───────────────────────────────────────────────────────────────────
SKILL_PATH = Path(__file__).parent.parent / "skills" / "figma-to-component" / "SKILL.md"


def load_skill(framework: str) -> str:
    if framework == "angular":
        return """You are a SENIOR Angular engineer. Your job:
1. Write the complete TypeScript @Component class
2. Enhance the provided HTML template with Angular directives and bindings

OUTPUT FORMAT — exactly THREE fenced code blocks in this order:
```typescript   ← complete .component.ts with imports, @Component, class
```html          ← the provided HTML template with *ngIf, *ngFor, [binding], (event), transloco pipe added
```scss          ← write ONLY ":host { display: block; }" — it will be replaced automatically

RULES:
1. SELECTOR: use the prefix from Project Constraints (e.g. plm-body, not app-body)
2. TEMPLATE SYNTAX: obey strictly — *ngIf/*ngFor OR @if/@for as specified
3. OnPush: always ChangeDetectionStrategy.OnPush
4. IMPORTS: include NgIf, NgFor, NgClass, AsyncPipe, CommonModule etc. for each directive used
5. STATE: MobX only if constrained — do NOT add BehaviorSubject/NgRx/signals unless asked
6. I18N: use {{ 'key' | transloco }} for ALL visible text, import TranslocoModule
7. UI LIB: use tm-button, tm-icon etc. from @toppanmerrill/tm-ui if constrained
8. ARIA: aria-label, role, aria-disabled on interactive elements
9. NO PLACEHOLDERS: no TODO, no ellipsis, no empty blocks
10. SUBSCRIPTIONS: takeUntilDestroyed(this.destroyRef) on every Observable
11. NGFOR HINTS: where the HTML has <!-- TODO: *ngFor="..." -->, apply the directive to the element below it
12. TEXT BINDINGS: wrap all placeholder text in transloco pipe: {{ 'key' | transloco }}

Match the Existing Component Pattern import/decorator style EXACTLY."""
    return (
        f"You are a senior {framework} developer. Generate a complete, production-ready component.\n"
        "Output ONE fenced code block only. No explanations. No placeholders. Full working code."
    )


def extract_component_name(metadata: str) -> str:
    try:
        data = json.loads(metadata)
        raw = data.get("name", "GeneratedComponent")
        # PascalCase from any separator
        return re.sub(r"[^a-zA-Z0-9]", " ", raw).title().replace(" ", "")
    except Exception:
        return "GeneratedComponent"


# ── Schemas ───────────────────────────────────────────────────────────────────
class GenerateRequest(BaseModel):
    fileKey: str = ""
    nodeId: str = ""
    projectPath: str = ""
    framework: str = ""  # "angular" | "react" | "" → auto-detect
    # Rich project context — set by the standalone agent for higher quality output
    componentName: str = ""
    designTokens: str = ""       # JSON string of CSS custom properties
    existingComponent: str = ""  # Source of a similar component for pattern matching
    projectConstraints: list[str] = Field(default_factory=list)  # e.g. ["use *ngIf", "selector prefix: plm-"]
    selectorPrefix: str = ""     # e.g. "plm"
    templateSyntax: str = ""     # "legacy" | "control-flow"
    model: str = ""              # optional OpenCode model ID for this request


class GenerateResponse(BaseModel):
    code: str          # .ts (Angular) or .tsx/.vue content
    template: str = "" # .html (Angular only)
    styles: str = ""   # .scss (Angular only)
    framework: str
    componentName: str


class ClearStorageRequest(BaseModel):
    target: str = "plugin_store"
    confirm: bool = False


class ClearStorageResponse(BaseModel):
    target: str
    cleared: dict[str, int]
    paths: list[str]


# ── Routes ────────────────────────────────────────────────────────────────────
@app.get("/health")
async def health():
    model     = configured_model() or "OpenCode config default"
    chroma_ok = Path(".chromadb").exists() or Path(os.getenv("CHROMA_PATH", ".chromadb")).exists()
    store_nodes = list(_plugin_store.keys())

    return {
        "status": "ok",
        "version": "2.2",
        "llm_provider": "opencode",
        "opencode_available": opencode_is_available(),
        "llm": "✅ OpenCode available" if opencode_is_available() else "❌ OpenCode executable not found",
        "model": model,
        "available_models": available_models(),
        "chromadb": chroma_ok,
        "plugin_store": {"nodes": len(store_nodes), "keys": store_nodes[:10]},
    }


@app.post("/storage/clear", response_model=ClearStorageResponse)
async def clear_storage(req: ClearStorageRequest):
    """Clear local storage after explicit confirmation."""
    valid_targets = {"plugin_store", "rag", "all"}
    if req.target not in valid_targets:
        raise HTTPException(status_code=400, detail="target must be plugin_store, rag, or all")
    if not req.confirm:
        raise HTTPException(status_code=400, detail="Destructive storage clearing requires confirm=true")

    cleared: dict[str, int] = {}
    paths: list[str] = []
    if req.target in {"plugin_store", "all"}:
        cleared["plugin_store"] = len(_plugin_store)
        _plugin_store.clear()
        _save_store()
        paths.append(str(_STORE_PATH))
    if req.target in {"rag", "all"}:
        cleared["rag"] = rag_svc.clear()
        paths.append(str(Path(os.getenv("CHROMA_PATH", ".chromadb")).resolve()))
    return ClearStorageResponse(target=req.target, cleared=cleared, paths=paths)


@app.websocket("/ws")
async def plugin_websocket(websocket: WebSocket):
    """Figma plugin connects here and pushes data or answers live requests."""
    global _ws_client
    await websocket.accept()
    _ws_client = websocket
    log.info("Plugin connected via WebSocket")
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                data = json.loads(raw)
                request_id = data.pop("requestId", None)
                if request_id and request_id in _pending_requests:
                    future = _pending_requests.pop(request_id)
                    if not future.done():
                        future.set_result(data)
                    log.info("Resolved Figma request %s", request_id)

                file_key  = data.get("fileKey", "unknown")
                node_id   = data.get("nodeId", "")
                if not node_id:
                    continue
                node_name = data.get("nodeName", "?")
                node_type = data.get("nodeType", "?")
                key = _store_key(file_key, node_id)
                _plugin_store[key] = data
                _save_store()

                # Log what arrived
                try:
                    meta       = json.loads(data.get("metadata", "{}"))
                    w          = meta.get("width",  "?")
                    h          = meta.get("height", "?")
                    fills      = meta.get("fills", [])
                    strokes    = meta.get("strokes", [])
                    effects    = meta.get("effects", [])
                    children   = meta.get("children", [])
                    layout     = meta.get("layoutMode", "none")
                    gap        = meta.get("itemSpacing", 0)
                    pad        = f"{meta.get('paddingTop',0)}/{meta.get('paddingRight',0)}/{meta.get('paddingBottom',0)}/{meta.get('paddingLeft',0)}"
                    radius     = meta.get("cornerRadius", 0)
                    opacity    = meta.get("opacity", 1)
                    font       = meta.get("fontName", {})
                    font_str   = f"{font.get('family','')}/{font.get('style','')}/{meta.get('fontSize','')}" if font else "-"
                    css_keys   = list(data.get("cssProperties", {}).keys())
                    vars_list  = [v.get("name","?") for v in data.get("variables", [])]
                    img_kb     = round(len(data.get("base64Image", "")) * 0.75 / 1024, 1)

                    # Summarise fills
                    fill_summary = []
                    for f in fills:
                        if f.get("type") == "SOLID":
                            c = f.get("color", {})
                            fill_summary.append(f"rgba({int(c.get('r',0)*255)},{int(c.get('g',0)*255)},{int(c.get('b',0)*255)},{round(c.get('a',1),2)})")
                        else:
                            fill_summary.append(f.get("type","?"))
                except Exception:
                    w = h = layout = gap = pad = radius = opacity = img_kb = "?"
                    fill_summary = children = css_keys = vars_list = effects = strokes = []
                    font_str = "-"

                log.info("━━━ Plugin data received ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
                log.info("  Node      : '%s' (%s)", node_name, node_type)
                log.info("  Key       : %s", key)
                log.info("  Size      : %s × %s px", w, h)
                log.info("  Layout    : %s  gap=%s  padding=%s", layout, gap, pad)
                log.info("  Radius    : %s  opacity=%s", radius, opacity)
                log.info("  Fills     : %s", fill_summary or "none")
                log.info("  Strokes   : %d  Effects: %d", len(strokes), len(effects))
                log.info("  Children  : %d  %s", len(children), [c.get("name","?") for c in children[:6]])
                log.info("  Typography: %s", font_str)
                log.info("  CSS props : %d  %s", len(css_keys), css_keys[:8])
                log.info("  Variables : %d  %s", len(vars_list), vars_list[:6])
                log.info("  Image     : %s KB (PNG)", img_kb)
                log.info("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")

                await websocket.send_text(json.dumps({"status": "stored", "key": key}))
            except Exception as e:
                log.error("WebSocket parse error: %s", e)
                await websocket.send_text(json.dumps({"status": "error", "detail": str(e)}))
    except WebSocketDisconnect:
        log.info("Plugin disconnected")
    finally:
        if _ws_client is websocket:
            _ws_client = None
            for request_id, future in _pending_requests.items():
                if not future.done():
                    future.set_result({
                        "status": "error",
                        "detail": "Figma plugin disconnected before replying.",
                    })
            _pending_requests.clear()


class PluginRequest(BaseModel):
    action: str
    nodeId: str | None = None
    nodeIds: list[str] = Field(default_factory=list)
    operation: str = ""
    params: dict = Field(default_factory=dict)


@app.post("/request")
async def request_from_plugin(request: PluginRequest):
    """Ask the open Figma Desktop plugin to extract a node or current selection."""
    if _ws_client is None:
        raise HTTPException(
            status_code=503,
            detail=(
                "No Figma plugin connected. Open Figma Desktop, run the figma-dev "
                "plugin, and leave its panel open."
            ),
        )

    request_id = uuid.uuid4().hex
    future = asyncio.get_running_loop().create_future()
    _pending_requests[request_id] = future

    try:
        await _ws_client.send_text(json.dumps({
            "type": "request",
            "requestId": request_id,
            "action": request.action,
            "nodeId": request.nodeId,
            "operation": request.operation,
            "nodeIds": request.nodeIds,
            "params": request.params,
        }))
        return await asyncio.wait_for(future, timeout=60)
    except asyncio.TimeoutError as error:
        _pending_requests.pop(request_id, None)
        raise HTTPException(
            status_code=504,
            detail=(
                "Timed out waiting for the Figma plugin. Keep the figma-dev "
                "plugin panel open in Figma Desktop."
            ),
        ) from error
    except Exception:
        _pending_requests.pop(request_id, None)
        raise


# ── /nodes — plugin store API (used by MCP server instead of reading disk) ────
@app.get("/nodes")
def nodes_list():
    """Return all nodes currently in the in-memory plugin store."""
    out = {}
    for key, node in _plugin_store.items():
        meta = node.get("metadata", "{}")
        if isinstance(meta, str):
            try:
                meta = json.loads(meta)
            except Exception:
                meta = {}
        out[key] = {
            "nodeId":   node.get("nodeId", ""),
            "nodeName": node.get("nodeName", node.get("name", "")),
            "nodeType": node.get("nodeType", node.get("type", "")),
            "pageName": node.get("pageName", ""),
            "width":    meta.get("width"),
            "height":   meta.get("height"),
            "hasImage": bool(node.get("base64Image")),
        }
    return out


@app.get("/nodes/{node_id:path}/image")
def nodes_image(node_id: str, file_key: str = ""):
    """Return the base64 PNG for a node (data URI format)."""
    _, node = _find_stored_node(node_id, file_key)
    if node is None:
        raise HTTPException(status_code=404, detail=f"Node '{node_id}' not found.")
    img = node.get("base64Image", "")
    if not img:
        raise HTTPException(status_code=404, detail="No image for this node.")
    return {"dataUri": f"data:image/png;base64,{img}"}


@app.get("/nodes/{node_id:path}")
def nodes_get(node_id: str, file_key: str = ""):
    """Return full node data for one node. Accepts both '16:13' and '16-13' forms."""
    found_key, found_node = _find_stored_node(node_id, file_key)

    if found_node is None:
        raise HTTPException(
            status_code=404,
            detail=(
                f"Node '{node_id}' is not in the local plugin store. "
                "Extract it with the figma-dev Figma Desktop plugin first."
            ),
        )

    # Return full node minus the large base64 field (retrieve via /nodes/{id}/image)
    result = {k: v for k, v in found_node.items() if k != "base64Image"}
    result["storeKey"] = found_key
    result["hasImage"] = bool(found_node.get("base64Image"))
    return result


@app.post("/generate", response_model=GenerateResponse)
async def generate(req: GenerateRequest):
    try:
        plugin_data = _resolve_node(req.fileKey, req.nodeId)
    except RuntimeError as e:
        raise HTTPException(status_code=404, detail=str(e))

    metadata = plugin_data.get("metadata", "{}")
    css = plugin_data.get("cssProperties", {})
    variables = plugin_data.get("variables", [])

    framework = req.framework or detect_framework(req.projectPath)

    # Ensure metadata is always a dict
    if isinstance(metadata, str):
        try:
            meta_obj = json.loads(metadata)
        except (json.JSONDecodeError, TypeError):
            meta_obj = {}
    else:
        meta_obj = metadata if isinstance(metadata, dict) else {}

    # Log what we're working with
    try:
        node_name  = plugin_data.get("nodeName", meta_obj.get("name", "?"))
        node_type  = meta_obj.get("type", "?")
        children_n = len(meta_obj.get("children", []))
        child_names = [c.get("name","?") for c in meta_obj.get("children", [])[:6]]
        layout     = meta_obj.get("layoutMode", "none")
        gap        = meta_obj.get("itemSpacing", 0)
        pad        = f"{meta_obj.get('paddingTop',0)}/{meta_obj.get('paddingRight',0)}/{meta_obj.get('paddingBottom',0)}/{meta_obj.get('paddingLeft',0)}"
        w          = meta_obj.get("width", "?")
        h          = meta_obj.get("height", "?")
        radius     = meta_obj.get("cornerRadius", 0)
        font       = meta_obj.get("fontName", {})
        font_str   = f"{font.get('family','')}/{font.get('style','')}/{meta_obj.get('fontSize','')}" if font else "-"
        css_names  = list(css.keys())[:8]
        var_names  = [v.get("name","?") for v in variables[:6]] if isinstance(variables, list) else []
        rag_names  = [v.get("name","?") for v in variables[:6]] if isinstance(variables, list) else []
    except Exception:
        node_name = node_type = layout = gap = pad = radius = font_str = "?"
        children_n = w = h = 0; child_names = css_names = var_names = []

    log.info("━━━ Generate request ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
    log.info("  Node      : '%s' (%s)", node_name, node_type)
    log.info("  Size      : %s × %s  radius=%s", w, h, radius)
    log.info("  Layout    : %s  gap=%s  padding=%s", layout, gap, pad)
    log.info("  Children  : %d  %s", children_n, child_names)
    log.info("  Typography: %s", font_str)
    log.info("  CSS props : %d  %s", len(css), css_names)
    log.info("  Variables : %d  %s", len(variables) if isinstance(variables, list) else 0, var_names)
    log.info("  Framework : %s", framework)
    log.info("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")

    similar = rag_svc.retrieve(metadata)
    log.info("RAG       retrieved %d similar component(s)", len(similar))

    # ── Deterministic SCSS + HTML skeleton from Figma data ────────────────────
    # Build these BEFORE calling the LLM so styles are pixel-perfect from Figma.
    # The LLM is only responsible for the TypeScript class and Angular wiring.
    try:
        prebuilt_scss = build_scss(
            css_props=css,
            meta=meta_obj,
            design_tokens_str=req.designTokens,
            component_name=req.componentName,
            framework=req.framework,
        )
        log.info("Figma CSS  built SCSS: %d chars", len(prebuilt_scss))
    except Exception as e:
        log.warning("Figma CSS  SCSS build failed: %s — LLM will generate styles", e)
        prebuilt_scss = ""

    try:
        prebuilt_html = build_html_skeleton(
            meta=meta_obj,
            component_name=req.componentName,
            selector_prefix=req.selectorPrefix or "app",
            template_syntax=req.templateSyntax or "legacy",
        )
        log.info("Figma HTML built skeleton: %d chars", len(prebuilt_html))
    except Exception as e:
        log.warning("Figma HTML skeleton failed: %s — LLM will generate HTML", e)
        prebuilt_html = ""

    skill = load_skill(framework)
    log.info("LLM       calling %s ...", framework)
    project_context = {
        "designTokens": req.designTokens,
        "existingComponent": req.existingComponent,
        "constraints": req.projectConstraints,
        "selectorPrefix": req.selectorPrefix,
        "templateSyntax": req.templateSyntax,
        "projectPath": req.projectPath,
    }

    try:
        code = await llm_svc.generate(
            skill, metadata, css, variables, similar, framework, project_context,
            prebuilt_scss=prebuilt_scss,
            prebuilt_html=prebuilt_html,
            model=req.model,
        )
    except Exception as e:
        log.exception("LLM generate failed")
        raise HTTPException(status_code=500, detail=f"LLM error: {e}")
    log.info("LLM       response received  len=%d chars", len(code))

    # Unpack Angular 3-file envelope if present
    template_str = ""
    styles_str = ""
    try:
        envelope = json.loads(code)
        if envelope.get("__angular3__"):
            code = envelope.get("ts", "")
            template_str = envelope.get("html", "")
            styles_str = envelope.get("scss", "")
    except Exception:
        pass

    # Auto-fix missing imports before returning
    if framework == "angular" and code:
        code = fix_imports(code)

    component_name = req.componentName or extract_component_name(metadata)
    rag_svc.store(metadata, code, component_name, framework)

    return GenerateResponse(code=code, template=template_str, styles=styles_str, framework=framework, componentName=component_name)


@app.get("/models")
async def models(refresh: bool = False):
    """Return the live OpenCode model catalog and configured default."""
    return {
        "provider": "opencode",
        "available": opencode_is_available(),
        "configuredModel": configured_model(),
        "models": available_models(refresh=refresh),
    }


# ── /task ─────────────────────────────────────────────────────────────────────
# General-purpose Angular/React coding task — generates/modifies ANY file type.
# Not limited to components — handles services, guards, pipes, directives,
# modules, resolvers, interceptors, stores, routing, model interfaces, etc.

_ARTIFACT_KEYWORDS: dict[str, list[str]] = {
    "service":     ["service", "svc", "http", "api", "fetch", "inject"],
    "guard":       ["guard", "canactivate", "auth", "permission", "role"],
    "pipe":        ["pipe", "transform", "filter", "format", "date", "currency"],
    "directive":   ["directive", "host listener", "attribute", "structural"],
    "module":      ["module", "ngmodule", "feature module", "lazy", "routing module"],
    "resolver":    ["resolver", "resolve", "prefetch", "pre-fetch"],
    "interceptor": ["interceptor", "http interceptor", "headers", "auth token", "bearer"],
    "store":       ["store", "mobx", "observable", "action", "state"],
    "model":       ["model", "interface", "type", "dto", "entity", "schema"],
    "routing":     ["routing", "routes", "router", "router-outlet", "lazy load"],
    "component":   ["component", "view", "page", "widget", "card", "modal", "dialog"],
    "modify":      ["add", "update", "modify", "change", "edit", "fix", "extend", "patch"],
}


def _detect_artifact_type(task: str) -> str:
    task_l = task.lower()
    scores: dict[str, int] = {}
    for atype, kws in _ARTIFACT_KEYWORDS.items():
        scores[atype] = sum(1 for kw in kws if kw in task_l)
    best = max(scores, key=lambda k: scores[k])
    return best if scores[best] > 0 else "any"


class TaskFile(BaseModel):
    path: str
    content: str
    action: str = "create"   # "create" | "modify"


class TaskRequest(BaseModel):
    task: str                           # Natural language description of what to do
    projectPath: str = ""
    framework: str = "angular"
    artifactType: str = ""              # override auto-detection
    selectorPrefix: str = ""
    templateSyntax: str = ""            # "legacy" | "control-flow"
    designTokens: str = ""
    constraints: list[str] = Field(default_factory=list)
    existingPattern: str = ""           # source of a similar file to match style
    existingFiles: list[TaskFile] = Field(default_factory=list)  # files to read/modify (pass full content)
    figmaNodeId: str = ""
    figmaFileKey: str = ""
    figmaContext: str = ""
    conversation: list[str] = Field(default_factory=list)
    model: str = ""                        # optional OpenCode model ID


class TaskResponse(BaseModel):
    files: list[TaskFile]
    artifactType: str


@app.post("/task", response_model=TaskResponse)
async def coding_task(req: TaskRequest):
    """
    Execute any Angular/React coding task and return file operations.
    Handles: components, services, guards, pipes, directives, modules,
             resolvers, interceptors, stores, routing, models, or any edit.
    """
    artifact_type = req.artifactType or _detect_artifact_type(req.task)
    framework = req.framework or detect_framework(req.projectPath)

    log.info("━━━ Task request ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
    log.info("  Task      : %s", req.task[:120])
    log.info("  Artifact  : %s  (framework: %s)", artifact_type, framework)
    log.info("  Project   : %s", req.projectPath or "(not specified)")
    log.info("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")

    project_context = {
        "framework":      framework,
        "selectorPrefix": req.selectorPrefix,
        "templateSyntax": req.templateSyntax,
        "constraints":    req.constraints,
        "existingPattern": req.existingPattern,
        "designTokens":   req.designTokens,
        "figmaNodeId":    req.figmaNodeId,
        "figmaFileKey":   req.figmaFileKey,
        "figmaContext":   req.figmaContext,
        "conversation":   req.conversation,
        "projectPath":     req.projectPath,
    }
    existing_files = [{"path": f.path, "content": f.content} for f in req.existingFiles]

    try:
        raw_files = await llm_svc.generate_task(
            task=req.task,
            artifact_type=artifact_type,
            project_context=project_context,
            existing_files=existing_files,
            model=req.model,
        )
    except Exception as e:
        log.exception("Task generation failed")
        raise HTTPException(status_code=500, detail=f"LLM error: {e}")

    files = [
        TaskFile(
            path=f.get("path", "generated.ts"),
            content=f.get("content", ""),
            action=f.get("action", "create"),
        )
        for f in raw_files
        if isinstance(f, dict) and f.get("content")
    ]

    if not files:
        raise HTTPException(status_code=500, detail="LLM returned no file content.")

    log.info("Task done  → %d file(s): %s", len(files), [f.path for f in files])
    return TaskResponse(files=files, artifactType=artifact_type)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=False)



