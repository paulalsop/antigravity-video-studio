#!/usr/bin/env node
/**
 * Exact LOC & anti-cheat average line-length verifier for AVT source scope:
 *   server/*.py (excluding server/tests/) + ui/src/**
 */

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, "..");

const BASELINE_LINES = 16810;
const BASELINE_CHARS = 629523;
const TARGET_MAX_LINES = Math.floor(BASELINE_LINES * 0.5); // 8405
const MAX_AVG_CPL = 75.0;

function collectFiles() {
  const serverDir = path.join(repoRoot, "server");
  const serverFiles = fs
    .readdirSync(serverDir)
    .filter((f) => f.endsWith(".py"))
    .sort()
    .map((f) => path.join(serverDir, f));

  const uiFiles = [];
  function walk(dir) {
    for (const ent of fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      const full = path.join(dir, ent.name);
      if (ent.isDirectory()) walk(full);
      else uiFiles.push(full);
    }
  }
  walk(path.join(repoRoot, "ui", "src"));
  return { serverFiles, uiFiles };
}

function measure(files) {
  let lines = 0;
  let chars = 0;
  const rows = [];
  for (const f of files) {
    const text = fs.readFileSync(f, "utf8");
    const nl = text.length === 0 ? 0 : text.split(/\r?\n/).length - (text.endsWith("\n") ? 1 : 0);
    const nc = text.length;
    lines += nl;
    chars += nc;
    rows.push({
      rel: path.relative(repoRoot, f),
      lines: nl,
      chars: nc,
      cpl: nc / Math.max(1, nl),
    });
  }
  return { files: files.length, lines, chars, cpl: chars / Math.max(1, lines), rows };
}

const { serverFiles, uiFiles } = collectFiles();
const sStat = measure(serverFiles);
const uStat = measure(uiFiles);
const totalFiles = sStat.files + uStat.files;
const totalLines = sStat.lines + uStat.lines;
const totalChars = sStat.chars + uStat.chars;
const totalCpl = totalChars / Math.max(1, totalLines);
const pctChange = ((totalLines - BASELINE_LINES) / BASELINE_LINES) * 100;

for (const [label, stat] of [
  ["server/*.py", sStat],
  ["ui/src/**", uStat],
]) {
  console.log(`\n[${label}] (${stat.files} files)`);
  for (const r of stat.rows) {
    console.log(
      `  ${r.rel.padEnd(42)} ${String(r.lines).padStart(5)} lines  ${String(r.chars).padStart(7)} chars  ${r.cpl.toFixed(1).padStart(5)} c/l`
    );
  }
  console.log(
    `  SUBTOTAL: ${stat.files} files, ${stat.lines} lines, ${stat.chars} chars, ${stat.cpl.toFixed(2)} c/l`
  );
}

console.log(
  `\nTOTAL: ${totalFiles} files, ${totalLines} lines (${pctChange >= 0 ? "+" : ""}${pctChange.toFixed(2)}% vs ${BASELINE_LINES}), ${totalChars} chars, ${totalCpl.toFixed(2)} c/l`
);
console.log(
  `GATES: LOC <= ${TARGET_MAX_LINES} (${totalLines <= TARGET_MAX_LINES ? "PASS" : "PENDING"}), AVG_CPL <= ${MAX_AVG_CPL.toFixed(1)} (${totalCpl <= MAX_AVG_CPL ? "PASS" : "FAIL"})`
);

if (process.argv.includes("--enforce")) {
  if (totalLines > TARGET_MAX_LINES || totalCpl > MAX_AVG_CPL) {
    process.exit(1);
  }
}
