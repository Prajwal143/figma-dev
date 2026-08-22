#!/usr/bin/env node

"use strict";

const fs = require("node:fs");
const path = require("node:path");
const ts = require("typescript");

const root = path.resolve(__dirname, "..");
const sourceRoot = path.join(root, "figma-plugin", "src");
const outputRoot = path.join(root, "figma-plugin", "dist");
const sources = [
  path.join(sourceRoot, "serializer.ts"),
  path.join(sourceRoot, "code.ts"),
];

fs.mkdirSync(outputRoot, { recursive: true });

const options = {
  target: ts.ScriptTarget.ES2017,
  module: ts.ModuleKind.None,
  lib: ["lib.es2017.d.ts"],
  strict: true,
  noEmitOnError: true,
  noEmit: false,
  outDir: outputRoot,
  rootDir: sourceRoot,
  typeRoots: [
    path.join(root, "node_modules", "@figma"),
    path.join(root, "node_modules", "@types"),
  ],
  types: ["plugin-typings"],
};

const program = ts.createProgram(sources, options);
const diagnostics = ts.getPreEmitDiagnostics(program);
if (diagnostics.length > 0) {
  console.error(ts.formatDiagnosticsWithColorAndContext(diagnostics, {
    getCanonicalFileName: (fileName) => fileName,
    getCurrentDirectory: () => root,
    getNewLine: () => "\n",
  }));
  process.exit(1);
}

const emitResult = program.emit();
if (emitResult.emitSkipped) {
  console.error("Figma plugin compilation was skipped.");
  process.exit(1);
}

const serializer = fs.readFileSync(path.join(outputRoot, "serializer.js"), "utf8");
const code = fs.readFileSync(path.join(outputRoot, "code.js"), "utf8");
const bundle = `${serializer}\n${code}`
  .replace(/^\s*import\s.+?;\s*$/gm, "")
  .replace(/^\s*export\s+/gm, "");

fs.writeFileSync(path.join(outputRoot, "code.js"), bundle, "utf8");
fs.rmSync(path.join(outputRoot, "serializer.js"), { force: true });

if (/^\s*(import|export)\s/m.test(bundle)) {
  console.error("Plugin bundle still contains module syntax.");
  process.exit(1);
}

if (/\b(?:interface|type)\s+[A-Za-z_$]/.test(bundle)) {
  console.error("Plugin bundle still contains TypeScript-only declarations.");
  process.exit(1);
}

console.log("Figma plugin bundle built: figma-plugin/dist/code.js");
