"""
figma_css.py — Full Figma tree -> SCSS + HTML converter.

Walks the entire metadata children tree and produces:
  :host { ... }     from top-level cssProperties (Figma dev-mode values, have var() forms)
  .class-name { ... } from every child node's layout/typography/color data
  Fully nested HTML skeleton reflecting the complete component structure

The LLM then only needs to:
  Write the TypeScript class (inputs, outputs, services, lifecycle)
  Add Angular directives / bindings to the EXISTING HTML skeleton
"""

import re
from collections import OrderedDict


def _parse_tokens(tokens_str: str) -> dict:
    result = {}
    for line in (tokens_str or "").splitlines():
        m = re.match(r"--(\w[\w-]*)\s*:\s*(.+?)(?:\s*!important)?;?$", line.strip())
        if m:
            result[m.group(1)] = m.group(2).strip()
    return result


def _build_reverse_tokens(tokens: dict) -> dict:
    """Build value→var() reverse lookup for O(1) token resolution."""
    return {v.strip(): f"var(--{k})" for k, v in tokens.items()}


def _resolve_token(value: str, tokens: dict, reverse: dict | None = None) -> str:
    stripped = str(value).strip()
    if reverse:
        return reverse.get(stripped, stripped)
    for name, tok_val in tokens.items():
        if tok_val.strip() == stripped:
            return f"var(--{name})"
    return stripped


def _kebab(name: str) -> str:
    ascii_only = re.sub(r"[^\x00-\x7F]", "", name)
    return re.sub(r"[^a-zA-Z0-9]+", "-", ascii_only).lower().strip("-")


def _rgba_from_fill(fill: dict):
    if not fill or fill.get("type") != "SOLID":
        return None
    if not fill.get("visible", True):
        return None
    c = fill.get("color", {})
    r = round(c.get("r", 0) * 255)
    g = round(c.get("g", 0) * 255)
    b = round(c.get("b", 0) * 255)
    op = fill.get("opacity", 1.0)
    if op < 1.0:
        return f"rgba({r},{g},{b},{op:.2f})"
    return f"rgb({r},{g},{b})"


def _background_from_fills(fills: list):
    for fill in (fills or []):
        if fill.get("visible", True) and fill.get("type") == "SOLID":
            return _rgba_from_fill(fill)
    return None


def _node_to_css(node: dict, tokens: dict, reverse: dict | None = None) -> OrderedDict:
    props = OrderedDict()
    t = node.get("type", "")
    lm = node.get("layoutMode", "")

    if lm in ("VERTICAL", "HORIZONTAL"):
        props["display"] = "flex"
        props["flex-direction"] = "column" if lm == "VERTICAL" else "row"
        if node.get("layoutWrap") == "WRAP":
            props["flex-wrap"] = "wrap"

    gap = node.get("itemSpacing") or 0
    if gap:
        props["gap"] = f"{gap}px"
    counter_gap = node.get("counterAxisSpacing") or 0
    if counter_gap and node.get("layoutWrap") == "WRAP":
        props["row-gap"] = f"{counter_gap}px"

    pt = node.get("paddingTop") or 0
    pr = node.get("paddingRight") or 0
    pb = node.get("paddingBottom") or 0
    pl = node.get("paddingLeft") or 0
    if any([pt, pr, pb, pl]):
        if pt == pb and pr == pl:
            if pt == pr:
                props["padding"] = f"{pt}px"
            else:
                props["padding"] = f"{pt}px {pr}px"
        else:
            props["padding"] = f"{pt}px {pr}px {pb}px {pl}px"

    cai = node.get("counterAxisAlignItems", "")
    if cai == "CENTER":
        props["align-items"] = "center"
    elif cai == "MAX":
        props["align-items"] = "flex-end"
    elif cai == "MIN" and lm:
        props["align-items"] = "flex-start"

    pai = node.get("primaryAxisAlignItems", "")
    if pai == "CENTER":
        props["justify-content"] = "center"
    elif pai == "MAX":
        props["justify-content"] = "flex-end"
    elif pai == "SPACE_BETWEEN":
        props["justify-content"] = "space-between"

    lg = node.get("layoutGrow") or 0
    la = node.get("layoutAlign", "")
    if lg == 1:
        props["flex"] = "1 0 0"
    if la == "STRETCH":
        props["align-self"] = "stretch"

    psm = node.get("primaryAxisSizingMode", "FIXED")
    csm = node.get("counterAxisSizingMode", "FIXED")
    w = node.get("width")
    h = node.get("height")

    if la == "STRETCH" and lm:
        props["width"] = "100%"
    elif w and psm == "FIXED" and lg != 1:
        props["width"] = f"{w}px"

    if h and csm == "FIXED" and lg != 1:
        props["height"] = f"{h}px"

    tl = node.get("topLeftRadius") or 0
    tr = node.get("topRightRadius") or 0
    br_r = node.get("bottomRightRadius") or 0
    bl_r = node.get("bottomLeftRadius") or 0
    cr = node.get("cornerRadius") or 0
    if any([tl, tr, br_r, bl_r]) and not (tl == tr == br_r == bl_r):
        props["border-radius"] = f"{tl}px {tr}px {br_r}px {bl_r}px"
    elif cr:
        props["border-radius"] = f"{cr}px"

    if t != "TEXT":
        fills = [f for f in (node.get("fills") or []) if f.get("visible", True)]
        bg = _background_from_fills(fills)
        if bg and bg not in ("rgba(0,0,0,0.00)", "rgba(0,0,0,0.0)"):
            props["background-color"] = _resolve_token(bg, tokens, reverse)

    if node.get("clipsContent") and t != "TEXT":
        props["overflow"] = "hidden"

    effects = [e for e in (node.get("effects") or []) if e.get("visible", True)]
    shadows = [e for e in effects if e.get("type") in ("DROP_SHADOW", "INNER_SHADOW")]
    blurs = [e for e in effects if e.get("type") in ("LAYER_BLUR", "BACKGROUND_BLUR")]

    if shadows:
        parts = []
        for s in shadows:
            c = s.get("color", {})
            sr = round(c.get("r", 0) * 255)
            sg = round(c.get("g", 0) * 255)
            sb = round(c.get("b", 0) * 255)
            sa = round(c.get("a", 1.0), 2)
            x = s.get("offset", {}).get("x", 0)
            y = s.get("offset", {}).get("y", 0)
            blur = s.get("radius", 0)
            spread = s.get("spread", 0)
            inset = "inset " if s.get("type") == "INNER_SHADOW" else ""
            parts.append(f"{inset}{x}px {y}px {blur}px {spread}px rgba({sr},{sg},{sb},{sa})")
        props["box-shadow"] = ", ".join(parts)

    if blurs:
        props["filter"] = f"blur({blurs[0].get('radius', 4)}px)"

    op = node.get("opacity", 1.0)
    if op is not None and float(op) != 1.0:
        props["opacity"] = str(round(float(op), 2))

    if t == "TEXT":
        fs = node.get("fontSize")
        if fs:
            props["font-size"] = _resolve_token(f"{fs}px", tokens, reverse)

        fn = node.get("fontName") or {}
        ff = fn.get("family")
        if ff:
            props["font-family"] = f"'{ff}', sans-serif"

        fw = node.get("fontWeight")
        if fw:
            props["font-weight"] = str(fw)

        lh = node.get("lineHeight") or {}
        if isinstance(lh, dict) and lh.get("value") and lh.get("unit") != "AUTO":
            lh_val = lh["value"]
            lh_unit = lh.get("unit", "PERCENT")
            if lh_unit == "PIXELS":
                props["line-height"] = f"{lh_val}px"
            elif lh_unit == "PERCENT" and lh_val != 100:
                props["line-height"] = f"{lh_val / 100:.2f}"

        ls = node.get("letterSpacing") or {}
        if isinstance(ls, dict) and ls.get("value", 0) != 0:
            ls_val = ls["value"]
            ls_unit = ls.get("unit", "PERCENT")
            if ls_unit == "PIXELS":
                props["letter-spacing"] = f"{ls_val}px"
            elif ls_unit == "PERCENT":
                props["letter-spacing"] = f"{ls_val / 100:.4f}em"

        ta = node.get("textAlignHorizontal", "")
        if ta == "CENTER":
            props["text-align"] = "center"
        elif ta == "RIGHT":
            props["text-align"] = "right"
        elif ta == "JUSTIFIED":
            props["text-align"] = "justify"

        fills = [f for f in (node.get("fills") or []) if f.get("visible", True)]
        clr = _background_from_fills(fills)
        if clr:
            props["color"] = _resolve_token(clr, tokens, reverse)

        if node.get("textTruncation") == "ENDING":
            props["overflow"] = "hidden"
            props["text-overflow"] = "ellipsis"
            props["white-space"] = "nowrap"

    for k in list(props.keys()):
        v = props[k]
        if not str(v).startswith("var("):
            resolved = _resolve_token(str(v), tokens, reverse)
            if resolved != v:
                props[k] = resolved

    return props


def build_scss(
    css_props: dict,
    meta: dict,
    design_tokens_str: str = "",
    component_name: str = "",
    framework: str = "angular",
) -> str:
    tokens = _parse_tokens(design_tokens_str)
    reverse = _build_reverse_tokens(tokens)
    blocks: list = []

    host_lines: list = []
    for key, val in (css_props or {}).items():
        prop = key.lower().replace("_", "-")
        val_str = str(val).strip()
        if val_str and val_str not in ("none", "undefined", "null", "NaN"):
            # Resolve host-level values against tokens too
            resolved = reverse.get(val_str, val_str)
            host_lines.append(f"  {prop}: {resolved};")

    if "display" not in (css_props or {}):
        lm = meta.get("layoutMode", "")
        if lm == "VERTICAL":
            host_lines.insert(0, "  flex-direction: column;")
            host_lines.insert(0, "  display: flex;")
        elif lm == "HORIZONTAL":
            host_lines.insert(0, "  flex-direction: row;")
            host_lines.insert(0, "  display: flex;")

    host_sel = ":host" if framework == "angular" else f".{_kebab(component_name or 'root')}-root"
    blocks.append(f"{host_sel} {{")
    blocks.extend(host_lines if host_lines else ["  display: block;"])
    blocks.append("}")

    seen: set = set()
    _node_counter = [0]

    def _walk(node: dict, depth: int = 0) -> None:
        if depth > 10:
            return
        for child in (node.get("children") or []):
            name = child.get("name", "")
            css_class = _kebab(name)
            if not css_class or css_class == "-":
                _node_counter[0] += 1
                css_class = f"node-{_node_counter[0]}"

            css = _node_to_css(child, tokens, reverse)

            if css and css_class not in seen:
                seen.add(css_class)
                blocks.append(f"\n.{css_class} {{")
                for prop, val in css.items():
                    blocks.append(f"  {prop}: {val};")
                blocks.append("}")

            _walk(child, depth + 1)

    _walk(meta)
    return "\n".join(blocks)


def _figma_type_to_tag(node_type: str, node_name: str, has_children: bool = False) -> str:
    name_l = node_name.lower()
    t = node_type.upper()

    if t == "TEXT":
        if any(k in name_l for k in ("title", "heading", "h1", "h2")):
            return "h3"
        if any(k in name_l for k in ("label", "caption", "hint", "description", "subtitle")):
            return "span"
        return "p"

    if t in ("FRAME", "COMPONENT", "INSTANCE", "GROUP"):
        # Only map to <button>/<input> if the node has NO children (leaf/void element)
        if not has_children:
            if any(k in name_l for k in ("button", "btn", "cta", "action")):
                return "button"
            if any(k in name_l for k in ("input", "field", "textfield", "search")):
                return "input"
        else:
            # Containers named like buttons still get <button> (valid to have children)
            if any(k in name_l for k in ("button", "btn", "cta", "action")):
                return "button"
        if any(k in name_l for k in ("image", "img", "photo", "thumbnail", "thumb", "avatar")):
            return "img"
        if any(k in name_l for k in ("icon",)):
            return "i"
        if any(k in name_l for k in ("list", "items", "attachments")):
            return "ul"
        if any(k in name_l for k in ("attachment", "row", "entry")):
            return "li"
        if any(k in name_l for k in ("nav", "menu", "breadcrumb", "tabs")):
            return "nav"
        if any(k in name_l for k in ("header",)):
            return "header"
        if any(k in name_l for k in ("footer",)):
            return "footer"
        if any(k in name_l for k in ("form",)) and "information" not in name_l:
            return "form"
        if any(k in name_l for k in ("section", "content", "body", "panel", "container", "task-info", "information")):
            return "section"
        return "div"

    if t == "VECTOR":
        return "span"

    return "div"


def _detect_repeated(children: list) -> set:
    from collections import Counter
    counts = Counter(c.get("name", "") for c in (children or []))
    return {name for name, cnt in counts.items() if cnt > 1}


def _build_html_node(node: dict, indent: int, template_syntax: str) -> list:
    pad = "  " * indent
    name = node.get("name", "node")
    n_type = node.get("type", "FRAME")
    children = node.get("children") or []
    tag = _figma_type_to_tag(n_type, name, has_children=bool(children))

    css_class = _kebab(re.sub(r"[^\x00-\x7F]", "", name))
    if not css_class or css_class == "-":
        css_class = f"node-{indent}"
    lines: list = []

    if tag == "img":
        lines.append(f'{pad}<img class="{css_class}" src="" alt="{name}" />')
        return lines
    if tag == "input":
        lines.append(f'{pad}<input class="{css_class}" type="text" placeholder="{name}" />')
        return lines
    if tag == "i":
        lines.append(f'{pad}<i class="{css_class}" aria-hidden="true"></i>')
        return lines

    if n_type == "TEXT" or not children:
        content = re.sub(r"[^\x00-\x7F]", "", name).strip()
        lines.append(f'{pad}<{tag} class="{css_class}">{content}</{tag}>')
        return lines

    repeated = _detect_repeated(children)
    emitted_repeated: set = set()

    is_list = tag == "ul" or (repeated and len(repeated) >= 1 and all(
        c.get("name", "") in repeated for c in children
    ))
    if is_list and tag not in ("ul", "nav"):
        tag = "ul"

    lines.append(f'{pad}<{tag} class="{css_class}">')

    for child in children:
        child_name = child.get("name", "")
        is_rep = child_name in repeated

        if is_rep and child_name in emitted_repeated:
            continue

        if is_rep:
            emitted_repeated.add(child_name)
            item_var = re.sub(r"-+", "_", _kebab(re.sub(r"[^\x00-\x7F]", "", child_name)))
            collection = item_var + "s"
            item_var = item_var.rstrip("s") if item_var.endswith("s") else item_var
            if template_syntax == "control-flow":
                lines.append(f'{pad}  <!-- @for ({item_var} of {collection}; track {item_var}) {{ -->')
            else:
                lines.append(f'{pad}  <!-- TODO: *ngFor="let {item_var} of {collection}" -->')

        lines.extend(_build_html_node(child, indent + 1, template_syntax))

        if is_rep and template_syntax == "control-flow":
            lines.append(f"{pad}  <!-- }} -->")

    lines.append(f"{pad}</{tag}>")
    return lines


def build_html_skeleton(
    meta: dict,
    component_name: str = "",
    selector_prefix: str = "app",
    template_syntax: str = "legacy",
) -> str:
    children = meta.get("children") or []
    if not children:
        return "<ng-content></ng-content>"

    lines: list = []
    repeated = _detect_repeated(children)
    emitted: set = set()

    for child in children:
        child_name = child.get("name", "")
        is_rep = child_name in repeated
        if is_rep and child_name in emitted:
            continue
        if is_rep:
            emitted.add(child_name)
        lines.extend(_build_html_node(child, 0, template_syntax))

    return "\n".join(lines)
