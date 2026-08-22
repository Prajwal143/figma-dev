#!/usr/bin/env node

"use strict";

const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "..");
const agent = path.join(root, "ai-service", "agent.py");
const invocationCwd = process.cwd();

function canRun(command) {
  const result = spawnSync(command, ["--version"], {
    cwd: root,
    stdio: "ignore",
    windowsHide: true,
  });
  return !result.error && result.status === 0;
}

function findPython() {
  const configured = process.env.FIGMA_DEV_PYTHON;
  const local = process.platform === "win32"
    ? path.join(root, "ai-service", ".venv", "Scripts", "python.exe")
    : path.join(root, "ai-service", ".venv", "bin", "python");
  const candidates = [
    configured,
    local,
    process.platform === "win32" ? "py" : "python3",
    "python",
  ].filter(Boolean);

  for (const candidate of candidates) {
    if ((path.isAbsolute(candidate) || candidate.includes(path.sep)) && !fs.existsSync(candidate)) {
      continue;
    }
    if (canRun(candidate)) return candidate;
  }
  return "";
}

if (!fs.existsSync(agent)) {
  console.error(`Standalone agent not found: ${agent}`);
  process.exit(1);
}

const python = findPython();
if (!python) {
  console.error(
    "Python 3.11+ was not found. Install ai-service/.venv or set FIGMA_DEV_PYTHON to a Python executable."
  );
  process.exit(1);
}

const result = spawnSync(python, [agent, ...process.argv.slice(2)], {
  // Keep the caller's directory. The agent uses it as the default project
  // when `figma-dev` is run without a positional path.
  cwd: invocationCwd,
  stdio: "inherit",
  windowsHide: false,
  env: process.env,
});

if (result.error) {
  console.error(`Could not start the standalone agent: ${result.error.message}`);
  process.exit(1);
}

process.exit(result.status ?? 1);
