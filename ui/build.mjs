import { build } from "esbuild";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const verifyOnly = process.argv.includes("--verify");

const distDir = path.join(__dirname, "dist");
fs.mkdirSync(distDir, { recursive: true });

const jsResult = await build({
  entryPoints: [path.join(__dirname, "src/app.tsx")],
  bundle: true,
  minify: true,
  format: "iife",
  target: ["es2022"],
  jsx: "automatic",
  jsxImportSource: "preact",
  write: false,
  metafile: false,
  define: {
    "process.env.NODE_ENV": '"production"',
  },
  loader: {
    ".css": "text",
  },
});

const jsCode = jsResult.outputFiles[0].text;
const cssPath = path.join(__dirname, "src/styles.css");
const cssRaw = fs.existsSync(cssPath) ? fs.readFileSync(cssPath, "utf8") : "";

const cssResult = await build({
  stdin: {
    contents: cssRaw,
    loader: "css",
    resolveDir: path.join(__dirname, "src"),
  },
  bundle: true,
  minify: true,
  write: false,
});
const cssCode = cssResult.outputFiles[0].text;

// Safely escape closing </script> inside bundled JS
const safeJs = jsCode.replace(/<\/script>/gi, "<\\/script>");

const html = `<!doctype html>
<html lang="zh-CN" data-theme="dark">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Antigravity Video Studio</title>
  <style>${cssCode}</style>
</head>
<body>
  <div id="root"></div>
  <script>${safeJs}</script>
</body>
</html>
`;

const outFile = path.join(distDir, "app.html");
fs.writeFileSync(outFile, html, "utf8");

const sizeBytes = Buffer.byteLength(html, "utf8");
const sizeKB = (sizeBytes / 1024).toFixed(1);
console.log(`[avt-ui] Built ${outFile} (${sizeKB} KB)`);

if (sizeBytes > 10 * 1024 * 1024) {
  console.error(`[avt-ui] ERROR: Bundle exceeds 10 MiB MCP App limit (${sizeKB} KB)`);
  process.exit(1);
}
if (verifyOnly) {
  if (!html.includes("Antigravity Video Studio") || sizeBytes < 4096) {
    console.error("[avt-ui] ERROR: Output verification failed.");
    process.exit(1);
  }

  // Strict zero-emoji regression check across all UI source files (v0.3.0 Studio Design System)
  const srcRoot = path.join(__dirname, "src");
  const emojiRegex = /(\p{Extended_Pictographic}|\uFE0F|[\u{1F1E6}-\u{1F1FF}]|[\u2600-\u27BF])/gu;
  const violations = [];
  function walk(dir) {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) {
        walk(full);
      } else if (entry.name.endsWith(".ts") || entry.name.endsWith(".tsx")) {
        const text = fs.readFileSync(full, "utf8");
        const lines = text.split("\n");
        lines.forEach((line, i) => {
          const matches = line.match(emojiRegex);
          if (matches) {
            violations.push(`${path.relative(__dirname, full)}:${i + 1} -> ${matches.join(" ")}`);
          }
        });
      }
    }
  }
  walk(srcRoot);
  if (violations.length > 0) {
    console.error("[avt-ui] ERROR: Decorative Unicode emoji/pictograph found in UI source:");
    for (const v of violations) console.error("  " + v);
    process.exit(1);
  }
  console.log("[avt-ui] Zero-emoji check PASSED (0 decorative emojis across ui/src).");
  console.log("[avt-ui] Bundle integrity check PASSED.");
}
