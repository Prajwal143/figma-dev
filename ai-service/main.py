from contextlib import asynccontextmanager
from pathlib import Path
from dotenv import load_dotenv
import asyncio
import json
import logging
import uuid

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("figma-dev")

load_dotenv(Path(__file__).parent / ".env")

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field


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


@asynccontextmanager
async def lifespan(app: FastAPI):
    _load_store()
    yield


app = FastAPI(title="Figma MCP Service", version="2.3.0", lifespan=lifespan)

# ── Schemas ───────────────────────────────────────────────────────────────────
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
    store_nodes = list(_plugin_store.keys())
    return {
        "status": "ok",
        "version": "2.3",
        "plugin_store": {"nodes": len(store_nodes), "keys": store_nodes[:10]},
    }


@app.post("/storage/clear", response_model=ClearStorageResponse)
async def clear_storage(req: ClearStorageRequest):
    """Clear local storage after explicit confirmation."""
    if req.target not in {"plugin_store", "all"}:
        raise HTTPException(status_code=400, detail="target must be plugin_store or all")
    if not req.confirm:
        raise HTTPException(status_code=400, detail="Destructive storage clearing requires confirm=true")

    cleared: dict[str, int] = {}
    paths: list[str] = []
    if req.target in {"plugin_store", "all"}:
        cleared["plugin_store"] = len(_plugin_store)
        _plugin_store.clear()
        _save_store()
        paths.append(str(_STORE_PATH))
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


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=False)



