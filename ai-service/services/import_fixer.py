"""
import_fixer.py
Statically analyses generated Angular .ts source and ensures all used symbols
have correct import statements.  Runs before the LLM fix loop so many errors
are resolved locally without spending an OpenCode model call.
"""
import re

# ── Known Angular / common library symbol → import path map ──────────────────
ANGULAR_IMPORTS: dict[str, str] = {
    # @angular/core
    "Component":          "@angular/core",
    "Input":              "@angular/core",
    "Output":             "@angular/core",
    "EventEmitter":       "@angular/core",
    "OnInit":             "@angular/core",
    "OnDestroy":          "@angular/core",
    "OnChanges":          "@angular/core",
    "SimpleChanges":      "@angular/core",
    "ChangeDetectionStrategy": "@angular/core",
    "ChangeDetectorRef":  "@angular/core",
    "ViewChild":          "@angular/core",
    "ViewChildren":       "@angular/core",
    "ElementRef":         "@angular/core",
    "HostBinding":        "@angular/core",
    "HostListener":       "@angular/core",
    "Inject":             "@angular/core",
    "Injectable":         "@angular/core",
    "signal":             "@angular/core",
    "computed":           "@angular/core",
    "effect":             "@angular/core",
    "inject":             "@angular/core",
    # @angular/common
    "CommonModule":       "@angular/common",
    "NgIf":               "@angular/common",
    "NgFor":              "@angular/common",
    "NgClass":            "@angular/common",
    "NgStyle":            "@angular/common",
    "AsyncPipe":          "@angular/common",
    "DatePipe":           "@angular/common",
    "CurrencyPipe":       "@angular/common",
    "DecimalPipe":        "@angular/common",
    "UpperCasePipe":      "@angular/common",
    "LowerCasePipe":      "@angular/common",
    "SlicePipe":          "@angular/common",
    # @angular/forms
    "FormsModule":        "@angular/forms",
    "ReactiveFormsModule": "@angular/forms",
    "FormBuilder":        "@angular/forms",
    "FormGroup":          "@angular/forms",
    "FormControl":        "@angular/forms",
    "Validators":         "@angular/forms",
    # @angular/router
    "RouterModule":       "@angular/router",
    "Router":             "@angular/router",
    "ActivatedRoute":     "@angular/router",
    "RouterLink":         "@angular/router",
    "RouterOutlet":       "@angular/router",
}

# Symbols that only appear in @Component.imports[] (standalone), not class body
STANDALONE_ONLY = {
    "CommonModule", "FormsModule", "ReactiveFormsModule", "RouterModule",
    "NgIf", "NgFor", "NgClass", "NgStyle", "AsyncPipe", "DatePipe",
    "RouterLink", "RouterOutlet",
}


def _existing_imports(source: str) -> dict[str, set[str]]:
    """Return {module_path: {symbol, ...}} for all existing import statements."""
    result: dict[str, set[str]] = {}
    for m in re.finditer(r"import\s*\{([^}]+)\}\s*from\s*['\"]([^'\"]+)['\"]", source):
        symbols = {s.strip() for s in m.group(1).split(",") if s.strip()}
        path = m.group(2)
        result.setdefault(path, set()).update(symbols)
    return result


def _used_symbols(source: str) -> set[str]:
    """Return all identifiers used in the source that match known Angular symbols."""
    # Match word boundaries to avoid false positives
    found = set()
    for sym in ANGULAR_IMPORTS:
        if re.search(rf"\b{re.escape(sym)}\b", source):
            found.add(sym)
    return found


def _first_import_line(source: str) -> int:
    """Return the line index of the first import statement, or 0."""
    for i, line in enumerate(source.splitlines()):
        if line.strip().startswith("import "):
            return i
    return 0


def fix_imports(ts_source: str) -> str:
    """
    Ensure all Angular symbols used in ts_source have import statements.
    Returns the corrected source.
    """
    existing = _existing_imports(ts_source)
    used = _used_symbols(ts_source)

    # Symbols that are used but not yet imported
    missing: dict[str, list[str]] = {}
    for sym in used:
        path = ANGULAR_IMPORTS[sym]
        already = existing.get(path, set())
        if sym not in already:
            missing.setdefault(path, []).append(sym)

    if not missing:
        return ts_source

    # Build new import lines to prepend
    new_lines = []
    for path, syms in sorted(missing.items()):
        syms_str = ", ".join(sorted(syms))
        new_lines.append(f"import {{ {syms_str} }} from '{path}';")

    lines = ts_source.splitlines()
    insert_at = _first_import_line(ts_source)
    for i, line in enumerate(new_lines):
        lines.insert(insert_at + i, line)

    result = "\n".join(lines)

    # Also ensure standalone: true has these modules in imports[]
    result = _fix_standalone_imports_array(result)

    return result


def _fix_standalone_imports_array(source: str) -> str:
    """
    If @Component has standalone: true, ensure all STANDALONE_ONLY symbols
    that are imported at the top-level are also listed in the imports: [] array.
    """
    if "standalone: true" not in source:
        return source

    # Find what's in the imports array already
    m = re.search(r"imports:\s*\[([^\]]*)\]", source)
    current_array_symbols: set[str] = set()
    if m:
        current_array_symbols = {s.strip() for s in m.group(1).split(",") if s.strip()}

    # Find what standalone symbols are top-level imported
    top_imports = _existing_imports(source)
    needed_in_array: list[str] = []
    for sym in STANDALONE_ONLY:
        path = ANGULAR_IMPORTS.get(sym, "")
        if path and sym in top_imports.get(path, set()) and sym not in current_array_symbols:
            needed_in_array.append(sym)

    if not needed_in_array:
        return source

    if m:
        existing_content = m.group(1).strip()
        new_content = (existing_content + ", " if existing_content else "") + ", ".join(needed_in_array)
        source = source[:m.start()] + f"imports: [{new_content}]" + source[m.end():]
    else:
        # Add imports array before the last ] of @Component
        source = re.sub(
            r"(standalone:\s*true,?)",
            r"\1\n  imports: [" + ", ".join(needed_in_array) + "],",
            source,
            count=1,
        )

    return source
