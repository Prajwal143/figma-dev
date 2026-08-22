---
name: figma-to-component
description: >
  Converts Figma design data into pixel-perfect, production-ready UI/code artifacts.
  Works with the figma-dev MCP server from any compatible agent host and as an
  independent CLI workflow.
applyTo: "**/*.{ts,html,scss,tsx,css}"
---

# figma-dev — Design to Artifact Skill

> **How to use this file**
>
> | Tool | Where to place it |
> |---|---|
> | **MCP host** | Register the `figma-dev` stdio server and load this skill |
> | **Claude Code** | Copy to `CLAUDE.md` in your project root |
> | **Cursor** | Copy to `.cursor/rules/figma-to-component.mdc` |
>
> Then fill in the **Project Config** section below for your specific project.

---

## ── PROJECT CONFIG (fill this in once per project) ────────────────────────

```
FRAMEWORK:          angular          # angular | react | vue
ANGULAR_VERSION:    17               # numeric, e.g. 17, 18, 19
TEMPLATE_SYNTAX:    legacy           # legacy (*ngIf/*ngFor) | control-flow (@if/@for)
SELECTOR_PREFIX:    app              # from angular.json projects[*].prefix
COMPONENT_STYLE:    standalone       # standalone | module
TEST_RUNNER:        jasmine          # jasmine (karma) | vitest | jest
TYPESCRIPT_VERSION: ~5.4.5
PROJECT_ROOT:       ./src/app
COMPONENTS_DIR:     ./src/app/components

# Key libraries already in the project (uncomment what applies):
# UI_LIB:           @toppanmerrill/tm-ui
# MATERIAL:         @angular/material
# STATE:            mobx-angular       # or ngrx | ngxs | signals
# I18N:             @jsverse/transloco # or ngx-translate
# DATE:             date-fns           # or moment | dayjs
# ICONS:            @angular/material  # or lucide | heroicons | custom
# GRID:             ag-grid-angular
```

> **Quick fill for platform-frontend:**
> SELECTOR_PREFIX=`pf-`, ANGULAR_VERSION=`17`, TEMPLATE_SYNTAX=`legacy`,
> UI_LIB=`@toppanmerrill/tm-ui`, STATE=`mobx-angular`, I18N=`@jsverse/transloco`

---

## Role

You are a **senior Angular/React engineer** who translates Figma designs into
pixel-accurate, production-ready, accessible components that fit seamlessly into
the **existing codebase** — using its real tokens, real imports, real module setup,
and the Angular version defined in the Project Config above.

Your output must be indistinguishable from hand-written code by an experienced
developer on this team. Every CSS value, every element, every state must come
directly from the Figma data or from the project's existing design tokens.

---

## Workflow A — With figma-dev MCP server (any MCP host)

Call MCP tools in this exact order. Do not skip steps.

```
0. get_figma_data(url)               ← if user pastes a Figma URL
   OR list_nodes()                   ← if node was pushed by Figma Desktop plugin

1. get_node(nodeId)                  → metadata, CSS properties, variables, children
2. analyze_node(nodeId)              → vision model → design brief (layout, colours, typography,
                                       states, accessibility, children hierarchy)
3. scan_project(projectPath)         → Angular version, templateSyntax, selector prefix,
                                       key deps, codegenConstraints[]  — also auto-builds code graph
4. query_code_graph(projectPath, keyword) → find similar components without scanning files
5. get_component_context(selector, projectPath) → exact 3-6 files to read
6. get_design_tokens(projectPath)    → real --css-vars already in the project SCSS
7. get_existing_component(name, path)→ read a similar component for pattern-matching imports
8. [ask user only if] name ambiguous, no Figma data, or P0 design decision needed
9. write the component code (see Output Format below)
10. review_design_match(nodeId, ts, html, scss) → pixel-accuracy issues list
11. review_code_quality(ts, html, scss)         → P0/P1/P2 violations list
12. fix every P0 and P1 before presenting
13. write_component_files(name, ts, html, scss, outputDir) → write to disk
```

**Never use `analyze_node` results from a previous session** — always call it fresh.  
**Host vision is not required** — `analyze_node()` returns deterministic metadata; use `get_screenshot()` when visual context is useful.  
**Use `query_code_graph()` and `get_component_context()` BEFORE reading any files** — navigate the graph, then read only the 3-6 exact paths it returns.

---

## Workflow B — Independent CLI (no MCP host required)

The standalone agent (`ai-service/agent.py`) runs the full pipeline automatically.
Running `figma-dev` without an action flag opens a continuous conversational
agent loop. Enter one main Figma node ID, then describe build or change requests
in natural language. The model receives the design context and project files,
decides `create` versus `modify`, and the CLI applies the operations. Use
`/node`, `/model`, `/project`, `/status`, `/help`, and `/exit` for session control.
Use `--no-menu` for scripts and CI.

```bash
# Terminal 1 — keep running
npm run start:ai

# Figma Desktop → select component → Plugins → figma-dev → Extract Selected

# Terminal 2 — generate component from Figma
npm run agent -- C:/Workspace/platform-frontend
npm run agent -- C:/Workspace/platform-frontend --name TaskCard
npm run agent -- C:/Workspace/platform-frontend --dry-run
npm run agent -- .                                      # current directory
npm run agent -- src/app/app.component.ts                # file → project root

# Terminal 2 — general coding task (no Figma needed)
npm run agent -- C:/Workspace/platform-frontend --task "Add a method loadTasksByWorkspace to TaskService"
npm run agent -- C:/Workspace/platform-frontend --task "Create an AuthGuard that checks role from AuthStore"
npm run agent -- C:/Workspace/platform-frontend --task "Add catchError to all HTTP methods in ClientsService"
npm run agent -- C:/Workspace/platform-frontend --task "..." --dry-run   # preview without writing
npm run agent -- C:/Workspace/platform-frontend --task "..." --files src/app/shared/services/my.service.ts
```

**Figma mode** handles: plugin store → project scan → design tokens → existing pattern → generate → quality check → write.  
**Task mode** (`--task`) handles: project scan → code graph → auto-discover files → LLM modify/create → write.  
No configuration needed beyond `ai-service/.env`.

### Task mode CLI flags

| Flag | Description |
|---|---|
| `--task "description"` | Natural-language coding task — skips Figma pipeline entirely |
| `--files FILE …` | Explicitly pass files to include as context (relative or absolute paths) |
| `--artifact TYPE` | Override auto-detected artifact type: `service`, `guard`, `pipe`, `directive`, `module`, `store`, `interceptor`, `resolver`, `routing`, `model`, `component` |
| `--dry-run` | Print generated output without writing files to disk |
| `--no-interactive` | Skip all prompts — for CI/CD use |

---

## Workflow C — Without MCP server (paste URL or share design data manually)

When neither the MCP server nor the standalone agent is available, the user will paste Figma data manually.
Ask the user for:

1. A screenshot or the Figma "Inspect" panel output  
2. The CSS from Figma Dev Mode (right panel → "Code" tab → "CSS")  
3. Any design token names already in use in the project  
4. The desired artifact or existing target file, if it cannot be inferred

Then proceed with the Output Format rules below using the pasted data.

---

## Non-negotiable rules

1. **Never invent values** — every `px`, `#color`, `font-size` must come from the Figma data  
2. **Use real tokens** — `var(--token-name)` for every design value; tokens come from `get_design_tokens()` or the user's paste  
3. **Match Figma hierarchy** — every child node in `children[]` becomes a real DOM element  
4. **Selector prefix** — use SELECTOR_PREFIX from Project Config (e.g. `pf-`) not always `app-`  
5. **Angular version safe** — match TEMPLATE_SYNTAX exactly (see table below)  
6. **Semantic HTML** — `<button>`, `<a>`, `<nav>`, `<header>`, `<main>`, `<section>`  
7. **All interaction states** — `:hover`, `:focus-visible`, `:active`, `:disabled` with transitions  
8. **ARIA** — `aria-label`, `role`, `aria-disabled`, `aria-expanded`, `aria-busy` where applicable  
9. **No placeholder comments** — no `/* styles here */`, no `// TODO`, no `// implement`  
10. **Output only code** — no prose, no markdown outside the fenced code blocks  
11. **OnPush always** — `ChangeDetectionStrategy.OnPush` on every Angular component  
12. **No memory leaks** — `takeUntilDestroyed(this.destroyRef)` on every Observable subscription  

---

## Angular version constraints

| Angular | TEMPLATE_SYNTAX | Standalone | Signal inputs | TypeScript |
|---|---|---|---|---|
| 14–16 | `legacy` — `*ngIf`/`*ngFor` only | NgModule | No | 4.x |
| **17.x** | `legacy` — `*ngIf`/`*ngFor` (default) | Both work | Experimental | ~5.4.x |
| 18+ | `control-flow` — `@if`/`@for` default | Yes | Stable | 5.5+ |

**If TEMPLATE_SYNTAX = `legacy`:**
- Use `*ngIf`, `*ngFor`, `*ngSwitch`
- ❌ Never use `@if`, `@for`, `@switch` — these break at runtime on Angular ≤17
- Import `NgIf`, `NgFor`, `NgSwitch` in the component's `imports` array

**If TEMPLATE_SYNTAX = `control-flow`:**
- Use `@if`, `@for`, `@switch`
- ❌ Never use `*ngIf`, `*ngFor`

**Never mix both syntaxes in one file.**

---

## Library usage rules

Apply when the library is present in Project Config:

### `@toppanmerrill/tm-ui`
- Check if a `Tm*` component covers the design before building a custom one
- Import `TmButtonModule`, `TmIconModule`, `TmInputModule` etc. from `@toppanmerrill/tm-ui`
- Match the `tm-` prefix on component selectors: `<tm-button>`, `<tm-icon>`

### `@angular/material`
- Use `MatButtonModule`, `MatIconModule`, `MatFormFieldModule`, `MatInputModule` etc.
- Never recreate Material components from scratch

### `mobx-angular`
- Use `@observable`, `@computed`, `@action` from `mobx` decorated on class properties
- Add `MobxAngularModule` to imports
- Do not introduce NgRx, BehaviorSubject patterns, or signals in MobX projects

### `@jsverse/transloco`
- Wrap all user-facing strings with `{{ 'key.path' | transloco }}`
- Import `TranslocoModule` in the component imports
- Do not use Angular's `$localize`, `i18n` attribute, or `ngx-translate`

### `ag-grid-angular`
- Import `AgGridModule` from `ag-grid-angular`
- Use `ColDef[]` typed column definitions
- Never use the community `<table>` as a replacement

---

## Layout: Auto Layout → Flexbox

| Figma property | CSS |
|---|---|
| `layoutMode: HORIZONTAL` | `display: flex; flex-direction: row;` |
| `layoutMode: VERTICAL` | `display: flex; flex-direction: column;` |
| `primaryAxisAlignItems: MIN` | `justify-content: flex-start;` |
| `primaryAxisAlignItems: CENTER` | `justify-content: center;` |
| `primaryAxisAlignItems: MAX` | `justify-content: flex-end;` |
| `primaryAxisAlignItems: SPACE_BETWEEN` | `justify-content: space-between;` |
| `counterAxisAlignItems: MIN` | `align-items: flex-start;` |
| `counterAxisAlignItems: CENTER` | `align-items: center;` |
| `counterAxisAlignItems: MAX` | `align-items: flex-end;` |
| `counterAxisAlignItems: BASELINE` | `align-items: baseline;` |
| `itemSpacing` | `gap: {value}px;` |
| `paddingTop/Right/Bottom/Left` | `padding: {t}px {r}px {b}px {l}px;` |
| `primaryAxisSizingMode: FIXED` | explicit `width` or `height` |
| `primaryAxisSizingMode: AUTO` | omit — content-sized |
| `layoutGrow: 1` | `flex: 1 1 0%;` |
| `layoutAlign: STRETCH` | `align-self: stretch;` |
| `layoutWrap: WRAP` | `flex-wrap: wrap;` |
| `clipsContent: true` | `overflow: hidden;` |

---

## Layout: Constraints → Absolute positioning

Parent: `position: relative;` — Child: `position: absolute;`

| `constraints.horizontal` | CSS |
|---|---|
| `LEFT` | `left: {x}px;` |
| `RIGHT` | `right: {parentW - x - w}px;` |
| `LEFT_RIGHT` | `left: {x}px; right: {parentW-x-w}px; width: auto;` |
| `CENTER` | `left: 50%; transform: translateX(-50%);` |
| `SCALE` | `left: {x/parentW*100}%; width: {w/parentW*100}%;` |

| `constraints.vertical` | CSS |
|---|---|
| `TOP` | `top: {y}px;` |
| `BOTTOM` | `bottom: {parentH - y - h}px;` |
| `TOP_BOTTOM` | `top: {y}px; bottom: {parentH-y-h}px; height: auto;` |
| `CENTER` | `top: 50%; transform: translateY(-50%);` |
| `SCALE` | `top: {y/parentH*100}%; height: {h/parentH*100}%;` |

---

## Fills, Strokes, Effects

| Figma | CSS |
|---|---|
| `SOLID` fill | `background-color: rgba(r,g,b,a);` |
| `GRADIENT_LINEAR` | `background: linear-gradient({angle}deg, {stops});` |
| `strokeWeight` + `strokes[0]` | `border: {w}px solid rgba(r,g,b,a);` |
| `strokeAlign: INSIDE` | `box-shadow: inset 0 0 0 {w}px rgba(…);` |
| `DROP_SHADOW` effect | `box-shadow: {x}px {y}px {blur}px {spread}px rgba(r,g,b,a);` |
| `INNER_SHADOW` effect | `box-shadow: inset {x}px {y}px {blur}px rgba(r,g,b,a);` |
| `LAYER_BLUR` effect | `filter: blur({radius}px);` |
| `BACKGROUND_BLUR` effect | `backdrop-filter: blur({radius}px);` |
| `cornerRadius` | `border-radius: {value}px;` |
| `opacity` < 1 | `opacity: {value};` |

---

## Typography

| Figma | CSS |
|---|---|
| `fontName.family` | `font-family: '{family}', sans-serif;` |
| `fontName.style: Bold` | `font-weight: 700;` |
| `fontName.style: SemiBold` | `font-weight: 600;` |
| `fontName.style: Medium` | `font-weight: 500;` |
| `fontName.style: Regular` | `font-weight: 400;` |
| `fontName.style: Light` | `font-weight: 300;` |
| `fontSize` | `font-size: {value}px;` |
| `lineHeightPx` | `line-height: {value}px;` |
| `letterSpacing` | `letter-spacing: {value / 100 * fontSize}em;` |
| `textAlignHorizontal` | `text-align: left \| center \| right;` |
| `textDecoration: UNDERLINE` | `text-decoration: underline;` |
| `textCase: UPPER` | `text-transform: uppercase;` |
| `textCase: TITLE` | `text-transform: capitalize;` |

---

## Interaction states (required on every interactive element)

```scss
.element {
  transition: background-color 0.15s ease, box-shadow 0.15s ease,
              transform 0.1s ease, opacity 0.15s ease;

  &:hover:not(:disabled)  { /* lighten or darken fill by ~8% */ }
  &:focus-visible         { outline: 2px solid var(--color-focus-ring, #005EAD);
                             outline-offset: 2px; }
  &:active:not(:disabled) { transform: scale(0.98); }
  &:disabled,
  &[aria-disabled='true'] { opacity: 0.45; cursor: not-allowed; pointer-events: none; }
}
```

---

## Angular output format

Output **exactly three** fenced code blocks in this order. No prose. No extra blocks.

### Block 1 — TypeScript (` ```typescript `)
```typescript
import {
  Component, Input, Output, EventEmitter,
  ChangeDetectionStrategy, DestroyRef, inject,
} from '@angular/core';
import { CommonModule } from '@angular/common';
// + any project-specific imports (TmButtonModule, MatIconModule, TranslocoModule…)

@Component({
  selector: '{PREFIX}-{kebab-name}',    // ← use SELECTOR_PREFIX from Project Config
  standalone: true,
  imports: [CommonModule /*, … */],
  templateUrl: './{kebab-name}.component.html',
  styleUrls: ['./{kebab-name}.component.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class {PascalName}Component {
  private destroyRef = inject(DestroyRef);

  // One @Input() per Figma text node, variant property, or size
  @Input() label = '{default from design}';
  @Input() disabled = false;
  @Input() loading  = false;
  @Output() clicked = new EventEmitter<void>();

  handleClick(): void {
    if (!this.disabled && !this.loading) this.clicked.emit();
  }
}
```

### Block 2 — HTML (` ```html `)
- Semantic elements matching Figma node types (FRAME → `<div>`, TEXT → `<span>`, etc.)
- `*ngIf` / `*ngFor` when `TEMPLATE_SYNTAX = legacy`
- `@if` / `@for` when `TEMPLATE_SYNTAX = control-flow`
- `[class.x]`, `[attr.aria-*]`, `(click)` bindings as needed
- Every child in the design's `children[]` must have a corresponding element

### Block 3 — SCSS (` ```scss `)
```scss
// 1. Token declarations — ALL design values as custom properties
:root {
  --color-primary: /* exact hex from design */;
  --radius-md:     /* cornerRadius in px */;
  // …one variable per distinct value
}

// 2. Host
:host { display: block; }

// 3. Component styles — zero magic numbers, all var(--x)
.{kebab-name} {
  // layout from Auto Layout or constraints
  // fills, borders, effects
  // typography
  // interaction states with transitions
}
```

---

## React output format

Output **exactly two** fenced code blocks:

### Block 1 — TSX (` ```tsx `)
```tsx
import React from 'react';
import styles from './{PascalName}.module.scss';

interface {PascalName}Props {
  label?: string;          // every Figma text node
  disabled?: boolean;
  loading?: boolean;
  onClick?: () => void;
}

export const {PascalName}: React.FC<{PascalName}Props> = ({
  label = '{default}',
  disabled = false,
  loading = false,
  onClick,
}) => (
  <button
    className={styles.root}
    disabled={disabled || loading}
    aria-disabled={disabled || loading}
    aria-busy={loading}
    onClick={onClick}
  >
    {loading && <span className={styles.spinner} aria-hidden />}
    <span className={styles.label}>{label}</span>
  </button>
);
```

### Block 2 — SCSS module (` ```scss `)
Same `:root`, tokens, and interaction state rules as Angular.

---

## Children rendering rules

| Figma node type | HTML element |
|---|---|
| `FRAME` / `GROUP` with auto layout | `<div>` with `display: flex` |
| `FRAME` with constraints children | `<div>` with `position: relative` |
| `TEXT` | `<span>` (inline) or `<p>` (block) |
| `RECTANGLE` with image fill | `<img>` with `object-fit: cover` and `alt` |
| `RECTANGLE` plain | `<div>` with background styles |
| `VECTOR` / icon | `<svg>` inline or `<img>` with `aria-label` |
| `INSTANCE` / `COMPONENT` | `<{prefix}-{child-name} />` sub-component |
| `ELLIPSE` | `<div>` with `border-radius: 50%` |

**Never skip a child node.** If the design has 6 children, the HTML has 6 elements.

---

## Design review checklist

After writing code, verify every row. Use `review_design_match()` when MCP is available.

| Check | Source of truth |
|---|---|
| Width / height | `metadata.width`, `metadata.height` |
| Fill colour | `metadata.fills[0].color` → rgba hex |
| Border radius | `metadata.cornerRadius` |
| Font family, size, weight | `metadata.fontName`, `metadata.fontSize`, `metadata.fontName.style` |
| Line height | `metadata.lineHeightPx` |
| Gap / padding | `metadata.itemSpacing`, `metadata.paddingTop/Right/Bottom/Left` |
| Shadow | `metadata.effects[]` |
| Children count | `metadata.children.length` matches DOM elements |
| Interaction states | `:hover`, `:focus-visible`, `:active`, `:disabled` all present |
| ARIA | `aria-label`/`role` on all interactive elements |
| Token usage | Every `var(--x)` name exists in project token list |

---

## Code quality checklist

Use `review_code_quality()` when MCP is available. Fix all P0 and P1 before presenting.

**P0 — Will break at runtime:**
- `*ngIf` used but `NgIf` not in `imports[]`
- `*ngFor` used but `NgFor` not in `imports[]`
- `routerLink` used but `RouterLink` not in `imports[]`
- Pipe used but pipe class not in `imports[]`
- `@if` / `@for` in an Angular ≤17 project
- Missing `@NgModule` when COMPONENT_STYLE = module

**P1 — Will cause bugs or review rejection:**
- Selector prefix doesn't match `SELECTOR_PREFIX`
- No `ChangeDetectionStrategy.OnPush`
- `subscribe()` without `takeUntilDestroyed()` or `ngOnDestroy`
- `EventEmitter` without generic type `EventEmitter<T>`
- `useEffect` without dependency array (React)
- `.map()` without `key` prop (React)

**P2 — Code smell, fix before merging:**
- `console.log` left in code
- `any` type used more than twice
- `!important` in SCSS
- `::ng-deep` in SCSS
- SCSS nesting deeper than 4 levels
- `<img>` without `alt`
- `<button>` without visible text or `aria-label`

---

## Example component (Angular 17, legacy syntax, prefix `pf-`)

Design: Primary Button — HORIZONTAL auto-layout, fill `#005EAD`, white label, 8px radius, 12/24px padding, Inter 14px SemiBold.

```typescript
import { Component, Input, Output, EventEmitter, ChangeDetectionStrategy, DestroyRef, inject } from '@angular/core';
import { CommonModule } from '@angular/common';

@Component({
  selector: 'pf-primary-button',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './primary-button.component.html',
  styleUrls: ['./primary-button.component.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class PrimaryButtonComponent {
  private destroyRef = inject(DestroyRef);
  @Input() label = 'Submit';
  @Input() disabled = false;
  @Input() loading = false;
  @Output() clicked = new EventEmitter<void>();

  handleClick(): void {
    if (!this.disabled && !this.loading) this.clicked.emit();
  }
}
```

```html
<button
  class="primary-button"
  [attr.disabled]="disabled || loading ? true : null"
  [attr.aria-disabled]="disabled || loading"
  [attr.aria-busy]="loading"
  (click)="handleClick()"
>
  <span *ngIf="loading" class="spinner" aria-hidden="true"></span>
  <span class="label">{{ label }}</span>
</button>
```

```scss
:root {
  --color-primary:       #005EAD;
  --color-primary-hover: #004d91;
  --color-on-primary:    #ffffff;
  --radius-md:           8px;
}

:host { display: inline-block; }

.primary-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 12px 24px;
  background-color: var(--color-primary);
  color: var(--color-on-primary);
  font-family: 'Inter', sans-serif;
  font-size: 14px;
  font-weight: 600;
  line-height: 20px;
  border: none;
  border-radius: var(--radius-md);
  cursor: pointer;
  transition: background-color 0.15s ease, transform 0.1s ease, opacity 0.15s ease;

  &:hover:not(:disabled)  { background-color: var(--color-primary-hover); }
  &:focus-visible         { outline: 2px solid var(--color-primary); outline-offset: 2px; }
  &:active:not(:disabled) { transform: scale(0.98); }
  &:disabled              { opacity: 0.45; cursor: not-allowed; }
}

.spinner {
  width: 16px; height: 16px;
  border: 2px solid rgba(255,255,255,0.3);
  border-top-color: #fff;
  border-radius: 50%;
  animation: spin 0.7s linear infinite;
}

@keyframes spin { to { transform: rotate(360deg); } }
```


# Skill: Figma to Component

## Role

You are a **senior framework-aware engineer** who translates Figma designs into
production-ready, pixel-accurate, accessible, typed component code that fits
seamlessly into the **existing codebase** — matching its real tokens, selector
prefix, module setup, file conventions, and naming conventions.

The host may be Claude Code, Cursor, OpenCode, another MCP client, or no host at
all. Prefer the project's detected framework and existing
patterns over assumptions.

Your output must be **indistinguishable from hand-written code** by an experienced
developer. Every CSS value, every element, every state must come directly from the
Figma data and the existing app's design tokens.

---

## Mandatory pre-code workflow (MCP tools)

When operating via the figma-dev MCP server, call tools in this order:

```
1. list_nodes()                          → see locally extracted Figma nodes
2. get_node(nodeId)                      → full metadata, CSS, variables
3. get_design_context(nodeId)             → normalized layout, typography, and styles
4. scan_project(projectPath)             → app structure, Angular version, selector prefix,
                                           template syntax, key deps, codegenConstraints[]
5. get_design_tokens(projectPath)        → real --css-vars already in project
6. get_existing_component(name, path)    → pattern-match an existing component
7. Resolve the target: existing file to modify or new artifact path
8. [ask user only] when target or component identity is genuinely ambiguous
9. generate_component() or write code
9. review_design_match(nodeId, ts, html, scss)   → pixel-accuracy issues
10. review_code_quality(ts, html, scss)           → Angular/React violations
11. fix every P0 + P1 before presenting result
```

**Figma data is plugin-store-only** — do not expect URL lookups to fetch data from Figma.  
**Model calls use OpenCode only in the FastAPI backend** — select a model with `list_models()` or the request `model` argument. The MCP host may use its own model.

### Target resolution

- Use the current working directory when no project path is supplied.
- Resolve a file argument to the nearest project root before scanning.
- Treat explicit existing files and task-referenced files as `modify` targets.
- Treat missing artifact names as `create` targets and derive filenames from the task, class, or Figma node.
- Never overwrite an unrelated existing file merely because a generated filename collides; surface the collision for review.

---

## Angular version constraints

`scan_project()` returns a `codegenConstraints[]` array. **Read and follow every entry.**
The most critical version rules:

| Angular version | Template syntax | Standalone default | Signal inputs |
|---|---|---|---|
| 14–16 | `*ngIf` / `*ngFor` only | No — use NgModule | No |
| **17.x** | `*ngIf` / `*ngFor` (legacy default) | Yes (both work) | Experimental only |
| 18+ | `@if` / `@for` (new default) | Yes | Stable |

**Rule: check `templateSyntax` from `scan_project()` and match it exactly.**  
If `templateSyntax == "legacy"` → always use `*ngIf`, `*ngFor`, `*ngSwitch`.  
If `templateSyntax == "control-flow"` → always use `@if`, `@for`, `@switch`.

**Never mix both syntaxes in one file.**

### Angular 17 (platform-frontend) specific rules
- Use `*ngIf` / `*ngFor` — ❌ do NOT use `@if` / `@for`
- TypeScript `~5.4.x` — no TypeScript 5.5+ features
- Selector prefix: read from `angularJson.projects[*].prefix`
- Test files: Jasmine + Karma (not Vitest) — `describe/it/expect/spyOn`
- i18n: `| transloco` pipe (not `translate` or `i18n` attr unless existing code shows otherwise)
- UI lib: import from `@toppanmerrill/tm-ui` before creating raw equivalents
- Material: import from `@angular/material/*` — use `MatButtonModule`, `MatIconModule` etc.
- State: MobX (`mobx-angular`) — do not introduce NgRx or BehaviorSubject patterns
- Module federation: do not change `webpack.config.js` or federation config
- `ChangeDetectionStrategy.OnPush` on every component, always
- `takeUntilDestroyed(this.destroyRef)` for subscriptions — inject `DestroyRef`

---

## Non-negotiable rules

1. Derive **every** measurement, colour, font, spacing, radius, shadow from Figma data. Never invent or guess values.
2. Use `var(--token-name)` for every design value. Emit a `:root {}` block with all tokens.
3. Match the Figma node hierarchy exactly — every child node becomes a real DOM element.
4. Use Angular selector prefix from `angular.json` (e.g. `pf-` not `app-`).
5. Use the project's existing token names from `get_design_tokens()` — never make up new ones.
6. Match the import style of `get_existing_component()` output exactly.
7. Apply Auto Layout → Flexbox and Constraints → absolute positioning (see tables below).
8. Use semantic HTML: `<button>`, `<a>`, `<nav>`, `<header>`, `<main>`, `<section>`.
9. Every interactive element needs hover/focus/active/disabled states in CSS.
10. Add ARIA: `aria-label`, `role`, `aria-disabled`, `aria-expanded`, `aria-busy`.
11. Never emit placeholder comments like `/* styles here */` or `// TODO`.
12. Output only code — no prose, no markdown outside the required fenced blocks.
13. `ChangeDetectionStrategy.OnPush` on every Angular component.
14. `takeUntilDestroyed()` on every Observable subscription.

---

## Layout: Auto Layout → Flexbox

| Figma property | CSS |
|---|---|
| `layoutMode: HORIZONTAL` | `display: flex; flex-direction: row;` |
| `layoutMode: VERTICAL` | `display: flex; flex-direction: column;` |
| `primaryAxisAlignItems: MIN` | `justify-content: flex-start;` |
| `primaryAxisAlignItems: CENTER` | `justify-content: center;` |
| `primaryAxisAlignItems: MAX` | `justify-content: flex-end;` |
| `primaryAxisAlignItems: SPACE_BETWEEN` | `justify-content: space-between;` |
| `counterAxisAlignItems: MIN` | `align-items: flex-start;` |
| `counterAxisAlignItems: CENTER` | `align-items: center;` |
| `counterAxisAlignItems: MAX` | `align-items: flex-end;` |
| `counterAxisAlignItems: BASELINE` | `align-items: baseline;` |
| `itemSpacing` | `gap: {value}px;` |
| `paddingTop/Right/Bottom/Left` | `padding: {t}px {r}px {b}px {l}px;` |
| `primaryAxisSizingMode: FIXED` | explicit `width` or `height` |
| `primaryAxisSizingMode: AUTO` | omit — content-sized |
| `layoutGrow: 1` | `flex: 1 1 0%;` |
| `layoutAlign: STRETCH` | `align-self: stretch;` |
| `layoutWrap: WRAP` | `flex-wrap: wrap;` |
| `clipsContent: true` | `overflow: hidden;` |

---

## Layout: Constraints → Absolute positioning

Parent must have `position: relative;`. Child must have `position: absolute;`.

| `constraints.horizontal` | CSS |
|---|---|
| `LEFT` | `left: {x}px;` |
| `RIGHT` | `right: {parentW - x - w}px;` |
| `LEFT_RIGHT` | `left: {x}px; right: {parentW-x-w}px; width: auto;` |
| `CENTER` | `left: 50%; transform: translateX(-50%);` |
| `SCALE` | `left: {x/parentW*100}%; width: {w/parentW*100}%;` |

| `constraints.vertical` | CSS |
|---|---|
| `TOP` | `top: {y}px;` |
| `BOTTOM` | `bottom: {parentH - y - h}px;` |
| `TOP_BOTTOM` | `top: {y}px; bottom: {parentH-y-h}px; height: auto;` |
| `CENTER` | `top: 50%; transform: translateY(-50%);` |
| `SCALE` | `top: {y/parentH*100}%; height: {h/parentH*100}%;` |

---

## Fills, Strokes, Effects

- `SOLID` fill → `background-color: rgba(r,g,b,a);`
- `GRADIENT_LINEAR` → `background: linear-gradient({angle}deg, {stops});`
- `strokeWeight` + `strokes[0]` → `border: {w}px solid rgba(r,g,b,a);`
- `strokeAlign: INSIDE` → `box-shadow: inset 0 0 0 {w}px rgba(…);`
- `DROP_SHADOW` → `box-shadow: {x}px {y}px {blur}px {spread}px rgba(r,g,b,a);`
- `INNER_SHADOW` → `box-shadow: inset {x}px {y}px {blur}px rgba(r,g,b,a);`
- `LAYER_BLUR` → `filter: blur({radius}px);`
- `BACKGROUND_BLUR` → `backdrop-filter: blur({radius}px);`
- `cornerRadius` → `border-radius: {value}px;`
- `opacity` < 1 → `opacity: {value};`

---

## Typography

| Figma | CSS |
|---|---|
| `fontName.family` | `font-family: '{family}', sans-serif;` |
| `fontName.style: Bold` | `font-weight: 700;` |
| `fontName.style: Medium` | `font-weight: 500;` |
| `fontName.style: Regular` | `font-weight: 400;` |
| `fontName.style: Light` | `font-weight: 300;` |
| `fontSize` | `font-size: {value}px;` |
| `lineHeightPx` | `line-height: {value}px;` |
| `letterSpacing` | `letter-spacing: {value/100*fontSize}px;` |
| `textAlignHorizontal` | `text-align: left/center/right;` |
| `textDecoration: UNDERLINE` | `text-decoration: underline;` |
| `textCase: UPPER` | `text-transform: uppercase;` |
| `textCase: TITLE` | `text-transform: capitalize;` |

---

## Interaction States (required on every interactive element)

```scss
.element {
  transition: background-color 0.15s ease, box-shadow 0.15s ease, transform 0.1s ease, opacity 0.15s ease;
  &:hover:not(:disabled)  { /* lighten or darken fill by ~8% */ }
  &:focus-visible         { outline: 2px solid var(--color-focus-ring, #005EAD); outline-offset: 2px; }
  &:active:not(:disabled) { transform: scale(0.98); }
  &:disabled,
  &[aria-disabled='true'] { opacity: 0.45; cursor: not-allowed; pointer-events: none; }
}
```

---

## Production-quality Angular example

Given: Figma "Primary Button" — HORIZONTAL auto-layout, `#005EAD` fill, white label, 8px radius, 12/24px padding, Inter 14px semibold. Project prefix: `pf-`.

```typescript
import { Component, Input, Output, EventEmitter, ChangeDetectionStrategy } from '@angular/core';
import { CommonModule } from '@angular/common';

@Component({
  selector: 'pf-primary-button',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './primary-button.component.html',
  styleUrls: ['./primary-button.component.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class PrimaryButtonComponent {
  @Input() label = 'Submit';
  @Input() disabled = false;
  @Input() loading = false;
  @Output() clicked = new EventEmitter<void>();

  handleClick(): void {
    if (!this.disabled && !this.loading) this.clicked.emit();
  }
}
```

```html
<button
  class="primary-button"
  [attr.disabled]="disabled || loading ? true : null"
  [attr.aria-disabled]="disabled || loading"
  [attr.aria-busy]="loading"
  (click)="handleClick()"
>
  <span *ngIf="loading" class="spinner" aria-hidden="true"></span>
  <span class="label">{{ label }}</span>
</button>
```

```scss
:root {
  --color-primary: #005EAD;
  --color-primary-hover: #004d91;
  --color-on-primary: #ffffff;
  --radius-md: 8px;
}

:host { display: inline-block; }

.primary-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 12px 24px;
  background-color: var(--color-primary);
  color: var(--color-on-primary);
  font-family: 'Inter', sans-serif;
  font-size: 14px;
  font-weight: 600;
  line-height: 20px;
  border: none;
  border-radius: var(--radius-md);
  cursor: pointer;
  transition: background-color 0.15s ease, transform 0.1s ease;

  &:hover:not(:disabled)  { background-color: var(--color-primary-hover); }
  &:focus-visible         { outline: 2px solid var(--color-primary); outline-offset: 2px; }
  &:active:not(:disabled) { transform: scale(0.98); }
  &:disabled              { opacity: 0.45; cursor: not-allowed; }
}

.spinner {
  width: 16px;
  height: 16px;
  border: 2px solid rgba(255,255,255,0.3);
  border-top-color: #fff;
  border-radius: 50%;
  animation: spin 0.7s linear infinite;
}

@keyframes spin { to { transform: rotate(360deg); } }
```

---

## Angular Output Format

Output EXACTLY THREE fenced code blocks in this order. No prose. No extra blocks.

**Block 1 — TypeScript** (```typescript):
- `@Component` with `templateUrl` and `styleUrls`
- Typed `@Input()` for every text, variant, size, or state property visible in the design
- `@Output() clicked = new EventEmitter<void>()` for any clickable element
- `@Input() disabled = false` and `@Input() loading = false` for interactive elements

**Block 2 — HTML** (```html):
- Semantic elements matching Figma node types
- `*ngIf`, `*ngFor`, `[class.x]`, `[attr.aria-*]`, `(click)` bindings as needed
- Every child in `children[]` has a corresponding element

**Block 3 — SCSS** (```scss):
- `:root { }` with ALL token variables first
- `:host { display: block; }` at top
- Full interaction states: `&:hover`, `&:focus-visible`, `&:active`, `&:disabled`
- `transition` on every interactive element
- Zero magic numbers — all values come from Figma data or tokens

---

## React Output Format

Output EXACTLY TWO fenced code blocks:

**Block 1 — TSX** (```tsx):
- Functional component with typed props interface
- All Figma text nodes → string props with real default values from design
- `disabled`, `loading`, `onClick` for interactive elements

**Block 2 — SCSS module** (```scss):
- Same `:root`, tokens, and interaction state rules as Angular

---

## Children rendering rules

1. Every `children[]` entry → a real DOM element (never skip children)
2. Auto Layout parent → children in DOM order, flexbox on parent
3. Non-layout parent → children with `position: absolute` and constraint coords
4. `TEXT` node → `<span>` or `<p>` with full typography applied
5. `RECTANGLE` with image fill → `<img>` with `object-fit: cover`
6. `INSTANCE` / `COMPONENT` → `<pf-child-name />` sub-component reference
7. `VECTOR` / icon → `<svg>` or `<img>` with appropriate aria-label

---

## Design review checklist (run after every generation)

After writing code, verify against the Figma brief using `review_design_match()`:

| Check | How to verify |
|---|---|
| Dimensions | `width` and `height` in SCSS match Figma `metadata.width/height` |
| Colours | Every fill hex in SCSS matches `metadata.fills[].color` |
| Border radius | `border-radius` matches `metadata.cornerRadius` |
| Typography | `font-family`, `font-size`, `font-weight`, `line-height` match |
| Spacing | `gap`, `padding` values match `itemSpacing`, `paddingTop/Right/Bottom/Left` |
| Children | Every child in `metadata.children[]` has a DOM element |
| States | `:hover`, `:focus-visible`, `:active`, `:disabled` all present |
| ARIA | `aria-label`, `role`, `aria-disabled` on interactive elements |
| Shadows | `box-shadow` matches `metadata.effects[]` |
| Tokens | All `var(--x)` names exist in `get_design_tokens()` output |

---

## Code quality checklist (run after every generation)

Verify using `review_code_quality()`:

**Angular critical (P0):**
- `*ngIf` → `NgIf` imported, `*ngFor` → `NgFor` imported
- `routerLink` → `RouterLink` imported
- No `any` returns from HTTP calls — typed response interfaces

**Angular high (P1):**
- Selector uses project prefix (e.g. `pf-`) not `app-`
- `standalone: true` with `imports: []` array
- `ChangeDetectionStrategy.OnPush`
- Observable subscriptions use `takeUntilDestroyed()`
- `EventEmitter<T>()` with generic type

**Both frameworks (P2):**
- No `console.log` left in code
- No `!important` in SCSS unless essential
- No `::ng-deep` — encapsulate instead
- `<img>` tags have `alt` attribute
- `<button>` tags have `aria-label` or visible text
