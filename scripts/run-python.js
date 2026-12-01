#!/usr/bin/env node

"use strict";

const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "..");
const serviceRoot = path.join(root, "ai-service");

function canRun(command) {
  const result = spawnSync(command, ["--version"], {
    cwd: serviceRoot,
    stdio: "ignore",
    windowsHide: true,
  });
  return !result.error && result.status === 0;
}

function findPython() {
  const configured = process.env.FIGMA_DEV_PYTHON;
  const candidates = [
    configured,
    path.join(serviceRoot, ".venv313", "Scripts", "python.exe"),
    path.join(serviceRoot, ".venv313", "bin", "python"),
    path.join(serviceRoot, ".venv", "Scripts", "python.exe"),
    path.join(serviceRoot, ".venv", "bin", "python"),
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

const python = findPython();
if (!python) {
  console.error(
    "Python 3.11+ was not found. Install ai-service/.venv313 (or .venv) or set FIGMA_DEV_PYTHON to a Python executable."
  );
  process.exit(1);
}

const args = process.argv.slice(2);
if (args.length === 0) {
  console.error("No Python command supplied.");
  process.exit(1);
}

const result = spawnSync(python, args, {
  cwd: serviceRoot,
  stdio: "inherit",
  windowsHide: false,
  env: process.env,
});

if (result.error) {
  console.error(`Could not start Python: ${result.error.message}`);
  process.exit(1);
}

process.exit(result.status ?? 1);
