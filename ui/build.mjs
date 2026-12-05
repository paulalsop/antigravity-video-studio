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
  console.log("[avt-ui] Bundle integrity check PASSED.");
}
