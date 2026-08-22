"""Cross-platform stdio launcher for the figma-dev MCP server."""

from __future__ import annotations

import os
import sys
import urllib.error
import urllib.request
from pathlib import Path


SERVICE_ROOT = Path(__file__).resolve().parent
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))


def main() -> None:
    try:
        from mcp_server import mcp
    except ModuleNotFoundError as error:
        raise SystemExit(
            "figma-dev MCP dependencies are missing for this Python interpreter. "
            "Run `python -m pip install -r ai-service/requirements.txt` and point "
            "your OpenCode MCP command at that interpreter."
        ) from error

    try:
        urllib.request.urlopen(
            f"{os.environ.get('AI_SERVICE_URL', 'http://127.0.0.1:8000').rstrip('/')}/health",
            timeout=2,
        ).close()
    except (urllib.error.URLError, TimeoutError):
        pass

    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
