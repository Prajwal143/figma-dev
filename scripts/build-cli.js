#!/usr/bin/env node

"use strict";

const fs = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "..");
const agent = path.join(root, "ai-service", "agent.py");
const outputDir = path.join(root, "bin");
const output = path.join(outputDir, "figma-dev.js");

if (!fs.existsSync(agent)) {
  console.error(`Cannot build CLI: missing ${agent}`);
  process.exit(1);
}

fs.mkdirSync(outputDir, { recursive: true });
fs.writeFileSync(
  output,
  `#!/usr/bin/env node

"use strict";

const { spawnSync } = require("node:child_process");
const path = require("node:path");

const root = path.resolve(__dirname, "..");
const invocationCwd = process.cwd();
const result = spawnSync(
  process.execPath,
  [path.join(root, "scripts", "run-agent.js"), ...process.argv.slice(2)],
  { cwd: invocationCwd, stdio: "inherit" }
);

process.exit(result.status ?? 1);
`,
  "utf8"
);
fs.chmodSync(output, 0o755);
console.log(`CLI launcher built: ${path.relative(root, output)}`);
