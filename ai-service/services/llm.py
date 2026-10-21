"""OpenCode-backed model service for figma-dev.

OpenCode owns provider authentication and the model catalog. This service only
selects an OpenCode model ID for each request and parses the JSONL response.
"""
import os
import re
import json
import asyncio
import shutil
import subprocess
import tempfile
from pathlib import Path

_opencode_models_cache: tuple[str, list[str]] | None = None
DEFAULT_OPENCODE_MODEL = "github-copilot/gpt-5.6-luna"


def opencode_binary() -> str:
    """Return the configured OpenCode executable, or an empty string."""
    configured = os.path.expandvars(os.path.expanduser(os.getenv("OPENCODE_BIN", "opencode").strip()))
    if not configured:
        return ""

    resolved = shutil.which(configured)
    if resolved:
        return resolved

    # OpenCode's default install location is not always added to PATH, most
    # commonly when the AI service is launched by an IDE rather than a shell.
    candidates = [
        os.path.expanduser("~/.opencode/bin/opencode"),
        os.path.expanduser("~/.opencode/bin/opencode.exe"),
        os.path.expanduser("~/.opencode/bin/opencode.cmd"),
    ]
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate

    # The FastAPI service commonly runs in the Windows virtualenv while
    # OpenCode/authentication lives in WSL. Use the WSL bridge when no native
    # OpenCode executable is available.
    if os.name == "nt":
        wsl = shutil.which("wsl.exe") or r"C:\Windows\System32\wsl.exe"
        if os.path.isfile(wsl):
            return wsl
    return ""


def _opencode_command_prefix() -> list[str]:
    """Return the executable and any bridge arguments for OpenCode."""
    executable = opencode_binary()
    if not executable:
        return []
    if Path(executable).name.lower() == "wsl.exe":
        return [
            executable,
            "--",
            os.getenv("OPENCODE_WSL_BIN", "/root/.opencode/bin/opencode"),
        ]
    if os.name == "nt" and Path(executable).suffix.lower() in {".cmd", ".bat"}:
        # .cmd/.bat shims (npm installs) cannot be spawned directly on Windows —
        # route them through cmd.exe.
        return ["cmd.exe", "/d", "/c", executable]
    return [executable]


def _opencode_path(path: str) -> str:
    """Convert a Windows path to a WSL path when OpenCode runs through WSL."""
    if not path or os.name != "nt" or not _opencode_command_prefix():
        return path
    if Path(_opencode_command_prefix()[0]).name.lower() != "wsl.exe":
        return path
    match = re.match(r"^([A-Za-z]):[\\/](.*)$", path)
    if not match:
        return path.replace("\\", "/")
    return f"/mnt/{match.group(1).lower()}/{match.group(2).replace(chr(92), '/') }"


def _model_key(value: str) -> str:
    """Normalize provider model IDs for matching renamed model versions."""
    provider, separator, name = value.partition("/")
    normalized_name = re.sub(r"[^a-z0-9]", "", name.lower())
    return f"{provider.lower()}/{normalized_name}" if separator else normalized_name


def _resolve_catalog_model(configured: str, models: list[str]) -> str:
    """Keep a stale OpenCode config from breaking every request."""
    if not models:
        return configured
    if not configured:
        # The service may run on Windows while OpenCode runs in WSL, so the
        # WSL config default is not visible to Python. Passing a live catalog
        # model prevents OpenCode from falling back to a stale config value.
        return models[0]
    if configured in models:
        return configured

    configured_key = _model_key(configured)
    exact_renamed = next((model for model in models if _model_key(model) == configured_key), "")
    if exact_renamed:
        return exact_renamed

    provider = configured.split("/", 1)[0].lower() if "/" in configured else ""
    same_provider = [model for model in models if model.lower().startswith(provider + "/")]
    return (same_provider or models)[0]


def configured_model() -> str:
    """Return a currently available configured OpenCode model when possible."""
    explicit = os.getenv("OPENCODE_MODEL", "").strip()
    configured = explicit or _read_opencode_config_model() or DEFAULT_OPENCODE_MODEL
    return _resolve_catalog_model(configured, _available_opencode_models())


def opencode_is_available() -> bool:
    return bool(opencode_binary())


def _read_opencode_config_model() -> str:
    """Read OpenCode's configured default without depending on its runtime."""
    configured_file = os.getenv("OPENCODE_CONFIG", "").strip()
    candidates = [Path(configured_file)] if configured_file else []
    config_dir = os.getenv("OPENCODE_CONFIG_DIR", "").strip()
    if config_dir:
        candidates.append(Path(config_dir) / "opencode.json")
    candidates.extend([
        Path.home() / ".config" / "opencode" / "opencode.json",
        Path.home() / ".config" / "opencode" / "opencode.jsonc",
        Path.home() / ".opencode" / "opencode.json",
    ])

    for path in candidates:
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        model = data.get("model", "") if isinstance(data, dict) else ""
        if isinstance(model, str):
            return model.strip()
    return ""


def _available_opencode_models() -> list[str]:
    """Return model references advertised by the local OpenCode catalog."""
    global _opencode_models_cache
    command_prefix = _opencode_command_prefix()
    if not command_prefix:
        return []
    cache_key = "\0".join(command_prefix)
    if _opencode_models_cache and _opencode_models_cache[0] == cache_key:
        return list(_opencode_models_cache[1])

    try:
        result = subprocess.run(
            [*command_prefix, "models", "--pure"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            check=False,
        )
        models = []
        for line in result.stdout.splitlines():
            value = line.strip()
            if "/" in value and not value.startswith(("[", "{")):
                models.append(value)
        if result.returncode != 0 or not models:
            # Newer OpenCode builds dropped --pure (they print usage instead).
            result = subprocess.run(
                [*command_prefix, "models"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
                check=False,
            )
            models = []
            for line in result.stdout.splitlines():
                value = line.strip()
                if "/" in value and not value.startswith(("[", "{")):
                    models.append(value)
    except (OSError, subprocess.TimeoutExpired):
        return []

    models = []
    for line in result.stdout.splitlines():
        value = line.strip()
        if "/" in value and not value.startswith(("[", "{")):
            models.append(value)
    _opencode_models_cache = (cache_key, models)
    return list(models)


def available_models(refresh: bool = False) -> list[str]:
    """Return model IDs currently advertised by the OpenCode installation."""
    global _opencode_models_cache
    if refresh:
        _opencode_models_cache = None
    return _available_opencode_models()


# ── Helpers ───────────────────────────────────────────────────────────────────

def _strip_think(raw: str) -> str:
    """Remove <think>…</think> blocks emitted by reasoning models (deepseek, qwen3…)."""
    return re.sub(r"<think>[\s\S]*?</think>", "", raw, flags=re.IGNORECASE).strip()


def _block(raw: str, langs: list[str]) -> str:
    """Extract the first fenced code block matching any of the given language tags."""
    clean = _strip_think(raw)
    pat = rf"```(?:{'|'.join(re.escape(l) for l in langs)})\s*\n([\s\S]*?)```"
    m = re.search(pat, clean, re.IGNORECASE)
    return m.group(1).strip() if m else ""


class ParsedComponent:
    def __init__(self, ts: str, html: str, scss: str):
        self.ts   = ts
        self.html = html
        self.scss = scss


def _parse_angular(raw: str) -> ParsedComponent:
    clean = _strip_think(raw)
    ts   = _block(clean, ["typescript", "ts"])
    html = _block(clean, ["html"])
    scss = _block(clean, ["scss", "css"])
    if not ts:
        all_blocks = re.findall(r"```[\w]*\n([\s\S]*?)```", clean)
        if all_blocks:
            ts = all_blocks[0].strip()
    return ParsedComponent(ts=ts, html=html, scss=scss)


def _extract_code(raw: str, framework: str) -> str:
    """Extract first TS/TSX/Vue code block for non-Angular frameworks."""
    m = re.search(r"```(?:typescript|ts|tsx|vue)\s*\n([\s\S]*?)```", raw, re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return re.sub(r"```[a-z]*\n?", "", raw).replace("```", "").strip()


# ── Public service ────────────────────────────────────────────────────────────

class LLMService:
    """
    OpenCode-only service. Model selection is resolved per request, so one
    process can switch between any models exposed by `opencode models`.
    """

    def __init__(self):
        # Reuse one OpenCode session per project/model so a conversational CLI
        # does not pay the full bootstrap cost on every turn.
        self._sessions: dict[str, str] = {}

    @staticmethod
    def _messages_prompt(messages: list[dict]) -> str:
        """Convert chat messages into one prompt for ``opencode run``."""
        sections = []
        for message in messages:
            role = str(message.get("role", "user")).upper()
            content = message.get("content", "")
            if isinstance(content, list):
                content = "\n".join(
                    str(item.get("text", ""))
                    for item in content
                    if isinstance(item, dict) and item.get("text")
                )
            sections.append(f"## {role}\n{content}")
        return "\n\n".join(sections)

    @staticmethod
    def _parse_opencode_events(stdout: str, stderr: str = "") -> tuple[str, str]:
        """Extract assistant text and session ID from OpenCode JSONL events."""
        text_parts: list[str] = []
        errors: list[str] = []
        session_id = ""
        for line in stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue

            event_type = event.get("type")
            session_id = str(
                event.get("sessionID")
                or event.get("sessionId")
                or session_id
            )
            part = event.get("part") if isinstance(event.get("part"), dict) else {}
            if event_type == "text":
                text = part.get("text") or event.get("text")
                if text:
                    text_parts.append(str(text))
            elif event_type == "error":
                error = event.get("error")
                if isinstance(error, dict):
                    error_data = error.get("data")
                    if isinstance(error_data, dict) and error_data.get("message"):
                        errors.append(str(error_data["message"]))
                    elif error.get("message"):
                        errors.append(str(error["message"]))
                elif error:
                    errors.append(str(error))

        if text_parts:
            return _strip_think("".join(text_parts).strip()), session_id
        if errors:
            raise RuntimeError("OpenCode request failed: " + "; ".join(errors))

        # Keep a useful diagnostic if a future OpenCode version changes its
        # event shape, while still accepting plain text output in test doubles.
        plain = stdout.strip()
        if plain and not plain.startswith("{"):
            return _strip_think(plain), session_id
        detail = stderr.strip() or "OpenCode returned no assistant text."
        raise RuntimeError(detail[-2000:])

    @staticmethod
    def _parse_opencode_output(stdout: str, stderr: str = "") -> str:
        """Extract assistant text from OpenCode's JSONL event stream."""
        text, _ = LLMService._parse_opencode_events(stdout, stderr)
        return text

    async def _complete_with_opencode(
        self,
        messages: list[dict],
        project_path: str = "",
        model: str = "",
    ) -> str:
        command_prefix = _opencode_command_prefix()
        if not command_prefix:
            raise RuntimeError(
                "The `opencode` executable was not found. "
                "Set OPENCODE_BIN to its full path or install OpenCode."
            )

        command = [
            *command_prefix,
            "run",
            "--format",
            "json",
            "--agent",
            os.getenv("OPENCODE_AGENT", "plan"),
        ]
        selected_model = model.strip() or configured_model()
        session_key = f"{os.path.abspath(project_path or '')}\0{selected_model}"
        session_id = self._sessions.get(session_key, "")
        if selected_model:
            command.extend(["--model", selected_model])
        if session_id:
            command.extend(["--session", session_id])

        try:
            timeout = max(30, int(os.getenv("OPENCODE_TIMEOUT", "300")))
        except ValueError:
            timeout = 300

        prompt = self._messages_prompt(messages)
        # OpenCode reads stdin as an additional prompt stream and can fail with
        # an opaque server error when no positional message exists. Keep normal
        # prompts as one argument, and attach a temporary file for large Figma
        # contexts so Windows command-line limits cannot truncate the prompt.
        try:
            arg_limit = max(1000, int(os.getenv("OPENCODE_ARG_MAX", "6000")))
        except ValueError:
            arg_limit = 6000
        prompt_file: str | None = None
        if len(prompt) > arg_limit:
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    suffix=".md",
                    prefix="figma-dev-prompt-",
                    delete=False,
                ) as handle:
                    handle.write(prompt)
                    prompt_file = handle.name
            except OSError as error:
                raise RuntimeError(f"Could not create the OpenCode prompt attachment: {error}") from error
            tail_args = [
                "--file",
                _opencode_path(prompt_file),
                "Use the attached prompt as the complete task. Return only the requested output.",
            ]
        else:
            tail_args = [prompt]

        # Operate on the project by running inside it — newer OpenCode builds
        # no longer accept a --dir flag.
        cwd = project_path if os.path.isdir(project_path) else None

        # Some OpenCode builds accept --pure/--auto; when the installed binary
        # does not recognize them, retry with the portable flag set.
        variants = [
            [*command, "--pure", "--auto", *tail_args],
            [*command, *tail_args],
        ]
        result = None
        try:
            for index, variant_command in enumerate(variants):
                result = await asyncio.to_thread(
                    subprocess.run,
                    variant_command,
                    input=None,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout,
                    check=False,
                    cwd=cwd,
                )
                if result.returncode == 0 or index == len(variants) - 1:
                    break
                lowered = result.stderr.lower()
                if (
                    "--pure" not in lowered
                    and "--auto" not in lowered
                    and "unrecognized" not in lowered
                    and "unknown" not in lowered
                ):
                    break  # failure unrelated to the compatibility flags
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(
                f"OpenCode timed out after {timeout}s. Increase OPENCODE_TIMEOUT for large designs."
            ) from error
        except OSError as error:
            raise RuntimeError(f"Could not start OpenCode: {error}") from error
        finally:
            if prompt_file:
                try:
                    os.unlink(prompt_file)
                except OSError:
                    pass

        if result.returncode != 0:
            detail = result.stderr.strip() or result.stdout.strip()
            raise RuntimeError(
                f"OpenCode exited with status {result.returncode}: {detail[-2000:]}"
            )
        text, returned_session = self._parse_opencode_events(result.stdout, result.stderr)
        if returned_session:
            self._sessions[session_key] = returned_session
        return text

    async def complete(
        self,
        system: str,
        user: str,
        temperature: float = 0.15,
        max_tokens: int = 4096,
        project_path: str = "",
        model: str = "",
    ) -> str:
        """Complete a prompt using the selected OpenCode model."""
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        return await self._complete_with_opencode(messages, project_path, model)

    # ── Component generation ──────────────────────────────────────────────────

    async def generate(
        self,
        skill_prompt: str,
        metadata: str,
        css: dict,
        variables: list,
        similar: list[str],
        framework: str,
        project_context: dict | None = None,
        prebuilt_scss: str = "",
        prebuilt_html: str = "",
        model: str = "",
    ) -> str:
        # OpenCode owns provider authentication; this service only supplies the
        # selected model and the project-aware prompt.
        context_parts: list[str] = []

        if project_context:
            prefix      = project_context.get("selectorPrefix", "")
            syntax      = project_context.get("templateSyntax", "")
            constraints = project_context.get("constraints", [])
            existing    = project_context.get("existingComponent", "")

            if prefix or syntax or constraints:
                lines = ["## Project Constraints (MUST follow):"]
                if prefix:
                    lines.append(f"- Selector prefix: `{prefix}-`")
                if syntax == "legacy":
                    lines.append("- Template syntax: *ngIf / *ngFor. Do NOT use @if / @for.")
                elif syntax == "control-flow":
                    lines.append("- Template syntax: @if / @for. Do NOT use *ngIf / *ngFor.")
                for c in constraints:
                    lines.append(f"- {c}")
                context_parts.append("\n".join(lines))

            if existing:
                trim = 600 if (prebuilt_html and prebuilt_scss) else 1500
                context_parts.append(
                    f"## Existing Component Pattern (MATCH this import/decorator style):\n{existing[:trim]}"
                )

        if not prebuilt_html and not prebuilt_scss:
            if similar:
                context_parts.append(f"## RAG Reference Component:\n{similar[0][:600]}")
            context_parts.append(f"## Figma Metadata:\n{metadata[:800]}")

        if prebuilt_html:
            context_parts.append(
                "## HTML Template — add Angular directives/bindings, keep all elements:\n"
                f"```html\n{prebuilt_html}\n```"
            )
        elif metadata:
            context_parts.append(f"## Figma Metadata:\n{metadata[:800]}")

        user_msg = "\n\n".join(context_parts) + f"\n\nGenerate the {framework} component now."

        raw = await self.complete(
            skill_prompt,
            user_msg,
            project_path=(project_context or {}).get("projectPath", ""),
            model=model,
        )

        if framework == "angular":
            parsed = _parse_angular(raw)
            final_scss = prebuilt_scss if prebuilt_scss else parsed.scss
            return json.dumps({
                "__angular3__": True,
                "ts":   parsed.ts,
                "html": parsed.html or prebuilt_html,
                "scss": final_scss,
            })
        return _extract_code(raw, framework)

    # ── Coding task ───────────────────────────────────────────────────────────

    async def generate_task(
        self,
        task: str,
        artifact_type: str,
        project_context: dict,
        existing_files: list[dict],
        model: str = "",
    ) -> list[dict]:
        """
        Execute any Angular/React coding task.
        Returns [{"path": str, "content": str, "action": "create"|"modify"}].
        """
        prefix        = project_context.get("selectorPrefix", "")
        syntax        = project_context.get("templateSyntax", "")
        framework     = project_context.get("framework", "angular")
        constraints   = project_context.get("constraints", [])
        existing_pat  = project_context.get("existingPattern", "")
        design_tokens = project_context.get("designTokens", "")
        figma_context = project_context.get("figmaContext", "")
        figma_node_id = project_context.get("figmaNodeId", "")
        conversation  = project_context.get("conversation", [])

        syntax_hint = (
            "*ngIf / *ngFor — do NOT use @if/@for" if syntax == "legacy"
            else "@if / @for — do NOT use *ngIf/*ngFor" if syntax == "control-flow"
            else "match project convention"
        )
        constraint_block = (
            "- Additional constraints:\n" + "\n".join(f"  {c}" for c in constraints)
            if constraints else ""
        )

        system = f"""You are a SENIOR {framework.upper()} engineer.

OUTPUT FORMAT — return ONE JSON array of file operations:
[
  {{"path": "src/app/path/file.ts", "action": "create", "content": "...full content..."}},
  {{"path": "src/app/existing.ts",  "action": "modify", "content": "...full modified file..."}}
]

RULES:
- modify: path MUST match exactly; content MUST be the ENTIRE file with your changes merged in
- create: full file, no placeholders, no TODO comments
- Return EVERY file that changes — never silently omit one
- If a main Figma design is supplied, treat it as the primary source of truth.
- Decide whether each output is `create` or `modify` from the task and project files.
- Do not ask the caller whether to create or modify; infer the correct operation.
- NEVER shorten existing code with "// ... existing code"
- Selector prefix: `{prefix}-`
- Template syntax: {syntax_hint}
- Always OnPush on components
- Always takeUntilDestroyed(this.destroyRef) on subscriptions
- Always | transloco pipe for visible text
- ARIA attributes on all interactive elements
- Output ONLY the JSON array — no prose, no markdown wrapper
{constraint_block}
{"- Design tokens available — use var() forms" if design_tokens else ""}"""

        parts = []
        if existing_pat:
            parts.append(f"## Project Pattern (match style EXACTLY):\n{existing_pat[:1200]}")
        if design_tokens:
            parts.append(f"## Design Tokens:\n{design_tokens[:400]}")
        if existing_files:
            parts.append(
                "## Existing files\n"
                "action='modify' → return full file with changes.\n"
                "action='read_only' → style reference only, do NOT include in output.\n"
            )
            for f in existing_files[:6]:
                label = " [READ ONLY]" if f.get("action") == "read_only" else ""
                parts.append(f"### {f['path']}{label}\n```typescript\n{f['content'][:1500]}\n```")
        if figma_context:
            parts.append(
                f"## Main Figma design node {figma_node_id or '(selected design)'}\n"
                "Use this design as the primary implementation source. Preserve its hierarchy, layout, typography, styles, and component intent.\n"
                f"```json\n{figma_context[:14000]}\n```"
            )
        if conversation:
            parts.append("## Recent session requests\n" + "\n".join(f"- {item}" for item in conversation[-6:]))
        parts.append(f"## Task ({artifact_type}):\n{task}")

        user = "\n\n".join(parts) + "\n\nOutput the JSON array now."

        raw = await self.complete(
            system,
            user,
            temperature=0.1,
            max_tokens=4096,
            project_path=project_context.get("projectPath", ""),
            model=model,
        )

        clean = _strip_think(raw)
        m = re.search(r"```(?:json)?\s*\n(\[[\s\S]*?\])\s*```", clean)
        if m:
            clean = m.group(1)
        else:
            m2 = re.search(r"(\[[\s\S]*\])", clean)
            if m2:
                clean = m2.group(1)

        try:
            files = json.loads(clean)
            if isinstance(files, list):
                return files
        except json.JSONDecodeError:
            pass

        # Fallback: single-file response
        print("  [llm] WARNING: response was not a JSON array — wrapping as single file")
        ts_content = _extract_code(raw, "typescript") or raw.strip()
        fallback_path = "src/app/generated.ts"
        if existing_files:
            from pathlib import PurePosixPath
            parent = str(PurePosixPath(existing_files[0].get("path", "")).parent)
            if parent and parent != ".":
                fallback_path = f"{parent}/generated.ts"
        cls_match = re.search(
            r'\b([A-Z][a-zA-Z]+(?:Service|Guard|Pipe|Directive|Module|Resolver|Interceptor|Store|Component))\b', task
        )
        if cls_match:
            words = re.findall(r'[A-Z][a-z0-9]*', cls_match.group(1))
            suffix = words[-1].lower()
            name   = '-'.join(w.lower() for w in words[:-1]) or words[0].lower()
            fallback_path = f"src/app/{name}.{suffix}.ts"
        return [{"path": fallback_path, "action": "create", "content": ts_content}]

    # ── Fix ───────────────────────────────────────────────────────────────────

    async def fix(
        self,
        ts_code: str,
        html_code: str,
        scss_code: str,
        errors: str,
        framework: str,
        project_path: str = "",
        model: str = "",
    ) -> str:
        """Fix TypeScript/lint errors in generated code."""
        if framework == "angular":
            system = (
                "You are an expert Angular developer fixing TypeScript and lint errors. "
                "Fix ALL listed errors without changing logic or styling. "
                "Output exactly THREE fenced code blocks: ```typescript, ```html, ```scss."
            )
        else:
            system = (
                f"You are an expert {framework} developer fixing TypeScript errors. "
                "Return ONLY the corrected file in one fenced code block."
            )

        files_block = f"### component.ts\n```typescript\n{ts_code}\n```"
        if html_code:
            files_block += f"\n\n### component.html\n```html\n{html_code}\n```"
        if scss_code:
            files_block += f"\n\n### component.scss\n```scss\n{scss_code}\n```"

        raw = await self.complete(
            system,
            f"{files_block}\n\n### Errors\n```\n{errors}\n```\n\nFix every error.",
            temperature=0.1,
            project_path=project_path,
            model=model,
        )
        if framework == "angular":
            parsed = _parse_angular(raw)
            return json.dumps({"__angular3__": True, "ts": parsed.ts, "html": parsed.html, "scss": parsed.scss})
        return _extract_code(raw, framework)
