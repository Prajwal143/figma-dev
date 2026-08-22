"""Patch agent.py v2: add ask() helper, URL parser, interactive mode."""
from pathlib import Path

src = Path("ai-service/agent.py")
c = src.read_text(encoding="utf-8")

# ── 1. Add ask() helper after info() ─────────────────────────────────────────
OLD_HELPERS = 'def info(msg): print(f"       {msg}")'
NEW_HELPERS = '''def info(msg): print(f"       {msg}")
def ask(msg: str, default: str = "") -> str:
    """Prompt the user and return their input (stripped). Returns default on empty."""
    hint = f" [{default}]" if default else ""
    try:
        val = input(f"\\n  ▶  {msg}{hint}: ").strip()
        return val if val else default
    except (EOFError, KeyboardInterrupt):
        print()
        import sys; sys.exit(0)'''

assert OLD_HELPERS in c, "helpers anchor not found"
c = c.replace(OLD_HELPERS, NEW_HELPERS, 1)

# ── 2. Add _parse_figma_url() before _load_store() ───────────────────────────
OLD_STORE = "# ── Plugin store ────────────────────────────────────────────────────────────"
NEW_STORE = """# ── Figma URL parser ─────────────────────────────────────────────────────────
import re as _re_url

def _parse_figma_url(url: str):
    \"\"\"Extract (file_key, node_id) from a Figma URL. Returns None if invalid.\"\"\"
    fk = _re_url.search(r"figma\\.com/(?:file|design)/([A-Za-z0-9_-]+)", url)
    if not fk:
        return None
    file_key = fk.group(1)
    nid = _re_url.search(r"[?&]node-id=([^&]+)", url) or _re_url.search(r"#([0-9]+:[0-9]+)", url)
    if not nid:
        return None
    node_id = nid.group(1).replace("%3A", ":").replace("%2F", "/")
    return file_key, node_id


# ── Plugin store ────────────────────────────────────────────────────────────"""

assert OLD_STORE in c, "store anchor not found"
c = c.replace(OLD_STORE, NEW_STORE, 1)

# ── 3. Replace run() signature to accept figma_url ───────────────────────────
OLD_SIG = "def run(project_path: str, component_name: str = \"\", framework: str = \"\",\n        output_dir: str = \"\", node_id: str = \"\", dry_run: bool = False):"
NEW_SIG = "def run(project_path: str, component_name: str = \"\", framework: str = \"\",\n        output_dir: str = \"\", node_id: str = \"\", dry_run: bool = False,\n        figma_url: str = \"\"):"

assert OLD_SIG in c, f"run() sig not found. snippet: {c[c.find('def run'):c.find('def run')+200]}"
c = c.replace(OLD_SIG, NEW_SIG, 1)

# ── 4. Replace plugin-store step to also try URL ─────────────────────────────
OLD_STORE_STEP = '''    # ── Load plugin store ─────────────────────────────────────────────────────────
    step(1, "Load Figma node from plugin store")
    store = _load_store()
    result = _pick_node(store, node_id)
    if not result:
        fail(
            "Plugin store is empty.\\n"
            "       Open Figma Desktop → select a component → run the figma-dev plugin → click Extract."
        )'''

NEW_STORE_STEP = '''    # ── Load plugin store / Figma URL ─────────────────────────────────────────────
    step(1, "Load Figma node")
    store = _load_store()
    result = _pick_node(store, node_id)
    used_url_file_key = ""

    if not result and figma_url:
        parsed = _parse_figma_url(figma_url)
        if parsed:
            used_url_file_key, nid_from_url = parsed
            # Check store by node_id from URL
            result = _pick_node(store, nid_from_url)
            if not result:
                # Not cached yet — will pass file_key+nodeId directly to /generate
                info(f"Node {nid_from_url} not in plugin store — will call AI service with REST data")
                # Build a minimal placeholder so the pipeline continues
                result = (
                    f"{used_url_file_key}:{nid_from_url}",
                    {"nodeId": nid_from_url, "nodeName": component_name or "Component",
                     "nodeType": "FRAME", "metadata": "{}", "base64Image": "",
                     "cssProperties": {}, "variables": []},
                )
        else:
            warn("Could not parse Figma URL — check format and try again")

    if not result:
        fail(
            "No Figma node found.\\n"
            "       Either:\\n"
            "         A) Extract in Figma Desktop → Plugins → figma-dev → Extract Selected\\n"
            "         B) Provide a Figma URL when prompted"
        )'''

assert OLD_STORE_STEP in c, "store step not found"
c = c.replace(OLD_STORE_STEP, NEW_STORE_STEP, 1)

# ── 5. Pass used_url_file_key to /generate ────────────────────────────────────
OLD_GENERATE_BODY = '''    parts = key.split(":", 1)
    file_key = parts[0]
    nid = node_data.get("nodeId") or (parts[1].replace(":", "-") if len(parts) > 1 else "")

    try:
        result_data = _post("/generate", {
            "fileKey": file_key,
            "nodeId": nid,'''

NEW_GENERATE_BODY = '''    parts = key.split(":", 1)
    file_key = used_url_file_key or parts[0]
    nid = node_data.get("nodeId") or (parts[1].replace(":", "-") if len(parts) > 1 else "")

    try:
        result_data = _post("/generate", {
            "fileKey": file_key,
            "nodeId": nid,'''

assert OLD_GENERATE_BODY in c, "generate body not found"
c = c.replace(OLD_GENERATE_BODY, NEW_GENERATE_BODY, 1)

# ── 6. Rewrite main() to be fully interactive ─────────────────────────────────
OLD_MAIN = '''# ── CLI entry point ───────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(
        description="figma-dev autonomous agent — Figma node → Angular/React component",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("project_path", help="Absolute path to the Angular/React project root")
    parser.add_argument("--name", default="", help="Component name (PascalCase)")
    parser.add_argument("--framework", default="", choices=["angular", "react", ""],
                        help="Framework override (auto-detected if omitted)")
    parser.add_argument("--output", default="", help="Output directory (absolute or relative to project)")
    parser.add_argument("--node", default="", help="Specific Figma node ID to use")
    parser.add_argument("--dry-run", action="store_true", help="Print files without writing them")

    args = parser.parse_args()

    project = args.project_path
    if not Path(project).exists():
        fail(f"Project path not found: {project}")

    out = args.output
    if out and not Path(out).is_absolute():
        out = str(Path(project) / out)

    run(
        project_path=project,
        component_name=args.name,
        framework=args.framework,
        output_dir=out,
        node_id=args.node,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    main()'''

NEW_MAIN = '''# ── CLI entry point ───────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(
        description="figma-dev autonomous agent — Figma node → Angular/React component",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
        add_help=True,
    )
    parser.add_argument("project_path", nargs="?", default="",
                        help="Absolute path to the Angular/React project root (prompted if omitted)")
    parser.add_argument("--name",      default="", help="Component name (PascalCase)")
    parser.add_argument("--framework", default="", choices=["angular", "react", ""],
                        help="Framework override (auto-detected if omitted)")
    parser.add_argument("--output",    default="", help="Output folder (absolute or relative to project)")
    parser.add_argument("--node",      default="", help="Specific Figma node ID to use")
    parser.add_argument("--dry-run",   action="store_true", help="Preview without writing files")
    parser.add_argument("--no-interactive", action="store_true",
                        help="Skip all prompts (CI mode — requires --node or populated plugin store)")
    args = parser.parse_args()

    interactive = not args.no_interactive

    # ── Banner ────────────────────────────────────────────────────────────────
    print(f"\\n{'═'*64}")
    print(f"  figma-dev agent  v2.0  —  {datetime.now().strftime('%H:%M:%S')}")
    print(f"{'═'*64}")

    # ── Check AI service first so we fail fast ────────────────────────────────
    try:
        with __import__('urllib.request').request.urlopen(f"{AI_URL}/health", timeout=3) as r:
            h = __import__('json').loads(r.read())
            ok(f"AI service ready  —  LLM: {h.get('llm', '?')}")
    except Exception:
        fail(
            f"AI service not running at {AI_URL}.\\n"
            "       Start it first:  npm run start:ai"
        )

    # ── Project path ──────────────────────────────────────────────────────────
    project = args.project_path
    if not project and interactive:
        project = ask("Path to your Angular/React project")
    if not project:
        fail("No project path provided. Pass it as an argument or answer the prompt.")
    if not Path(project).exists():
        fail(f"Project path not found: {project}")
    info(f"Project: {project}")

    # ── Figma node source ─────────────────────────────────────────────────────
    store = _load_store()
    figma_url = ""
    node_id = args.node

    if not node_id:
        # Check plugin store
        latest = _pick_node(store)
        if latest:
            key, nd = latest
            node_name = nd.get("nodeName") or nd.get("name", "?")
            node_type = nd.get("nodeType", "?")
            meta = nd.get("metadata", "{}")
            if isinstance(meta, str):
                try: meta = __import__('json').loads(meta)
                except: meta = {}
            w, h = meta.get("width","?"), meta.get("height","?")
            print(f"\\n  Plugin store has:  '{node_name}' ({node_type}, {w}×{h}px)")
            if interactive:
                choice = ask(
                    "Press Enter to use this node, or paste a Figma URL to use a different one",
                    default="use above"
                )
                if choice and choice != "use above" and "figma.com" in choice:
                    figma_url = choice
        else:
            # Store empty — must ask for URL
            if interactive:
                print("\\n  Plugin store is empty.")
                print("  You can either:")
                print("    A) Extract in Figma Desktop → Plugins → figma-dev → Extract Selected, then press Enter")
                print("    B) Extract the node in Figma Desktop, then press Enter")
                figma_url = ask("Press Enter after extracting in the plugin")
            else:
                fail(
                    "Plugin store is empty and --no-interactive is set.\\n"
                    "       Extract a component via the Figma plugin first, or remove --no-interactive."
                )

    # ── Component name ────────────────────────────────────────────────────────
    component_name = args.name
    if not component_name and interactive:
        # Derive default from store node or URL
        default_name = ""
        if not figma_url:
            nd_result = _pick_node(store, node_id) if node_id else _pick_node(store)
            if nd_result:
                _, nd = nd_result
                default_name = _to_pascal(nd.get("nodeName") or nd.get("name", ""))
        component_name = ask("Component name", default=default_name or "MyComponent")

    # ── Output folder ─────────────────────────────────────────────────────────
    out = args.output
    if out and not Path(out).is_absolute():
        out = str(Path(project) / out)

    # ── Confirm and go ────────────────────────────────────────────────────────
    if interactive and not args.dry_run:
        print(f"\\n  Ready to generate:")
        print(f"       Component : {component_name or '(derived from Figma node)'}")
        print(f"       Project   : {project}")
        print(f"       Dry run   : no — will write files")
        confirm = ask("Press Enter to start, or type 'n' to cancel", default="")
        if confirm.lower() == "n":
            print("  Cancelled.")
            return

    print()  # blank line before pipeline output

    run(
        project_path=project,
        component_name=component_name,
        framework=args.framework,
        output_dir=out,
        node_id=node_id,
        dry_run=args.dry_run,
        figma_url=figma_url,
    )


if __name__ == "__main__":
    main()'''

assert OLD_MAIN in c, "main() not found"
c = c.replace(OLD_MAIN, NEW_MAIN, 1)

src.write_text(c, encoding="utf-8")
print("Patched OK — length:", len(c))
