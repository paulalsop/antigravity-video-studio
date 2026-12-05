#!/usr/bin/env bash
set -euo pipefail

export PATH="/opt/homebrew/bin:/usr/local/bin:${HOME}/.local/bin:${PATH}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_TARGET="${HOME}/.gemini/config/plugins/avt"
MODE="symlink"

for arg in "$@"; do
  case "${arg}" in
    --copy) MODE="copy" ;;
    --symlink) MODE="symlink" ;;
    --help|-h)
      echo "Usage: ./install.sh [--symlink | --copy]"
      echo "  Builds the AVT Studio UI, syncs Python dependencies with uv, checks ffmpeg,"
      echo "  and installs the plugin to ~/.gemini/config/plugins/avt."
      exit 0
      ;;
    *)
      echo "ERROR: Unknown option '${arg}'. Use --symlink, --copy, or --help." >&2
      exit 1
      ;;
  esac
done

echo "==> [1/5] Checking dependencies..."
if ! command -v uv >/dev/null 2>&1; then
  echo "ERROR: 'uv' is required (Python >=3.12 manager). Install via: brew install uv" >&2
  exit 1
fi
if ! command -v node >/dev/null 2>&1 || ! command -v npm >/dev/null 2>&1; then
  echo "ERROR: 'node' (>=20) and 'npm' are required to build the Studio UI." >&2
  exit 1
fi
NODE_MAJOR="$(node -p "parseInt(process.versions.node.split('.')[0], 10)" 2>/dev/null || echo 0)"
if [[ "${NODE_MAJOR}" -lt 20 ]]; then
  echo "WARNING: Node.js >= 20 is recommended (found v$(node -v))." >&2
fi
if ! command -v ffmpeg >/dev/null 2>&1 || ! command -v ffprobe >/dev/null 2>&1; then
  echo "WARNING: 'ffmpeg' / 'ffprobe' not found. Motion card rendering and video mastering require FFmpeg." >&2
  echo "         Install via: brew install ffmpeg" >&2
else
  echo "    ffmpeg: $(ffmpeg -version | head -n 1)"
fi

echo "==> [2/5] Building Commercial Studio UI (ui/dist/app.html)..."
(
  cd "${SCRIPT_DIR}/ui"
  npm install --no-audit --no-fund
  npm run typecheck
  npm run build
)
if [[ ! -f "${SCRIPT_DIR}/ui/dist/app.html" ]]; then
  echo "ERROR: Expected UI bundle '${SCRIPT_DIR}/ui/dist/app.html' was not created." >&2
  exit 1
fi

echo "==> [3/5] Syncing Python MCP Server environment via uv..."
(
  cd "${SCRIPT_DIR}/server"
  uv sync
)

chmod +x "${SCRIPT_DIR}/bin/avt-server" "${SCRIPT_DIR}/install.sh"

echo "==> [4/5] Installing plugin to ${PLUGIN_TARGET} (${MODE})..."
mkdir -p "$(dirname "${PLUGIN_TARGET}")"
if [[ "${MODE}" == "symlink" ]]; then
  if [[ -L "${PLUGIN_TARGET}" || -e "${PLUGIN_TARGET}" ]]; then
    rm -rf "${PLUGIN_TARGET}"
  fi
  ln -s "${SCRIPT_DIR}" "${PLUGIN_TARGET}"
else
  rm -rf "${PLUGIN_TARGET}"
  mkdir -p "${PLUGIN_TARGET}"
  # Exclude server/.venv when copying because virtualenv shebangs embed absolute source paths!
  rsync -a \
    --exclude ".git" \
    --exclude "ui/node_modules" \
    --exclude "server/.venv" \
    --exclude "avt-projects" \
    --exclude "docs/*.pdf" \
    --exclude "**/__pycache__" \
    --exclude ".pytest_cache" \
    "${SCRIPT_DIR}/" "${PLUGIN_TARGET}/"
  echo "    Rebuilding isolated Python virtualenv in copied target..."
  (
    cd "${PLUGIN_TARGET}/server"
    uv sync
  )
fi

echo "==> [5/5] Refreshing Antigravity MCP servers (best-effort)..."
if command -v agy >/dev/null 2>&1; then
  agy plugin enable avt >/dev/null 2>&1 || true
fi

echo ""
echo "Antigravity Video Studio (avt) installed successfully!"
echo "  Plugin path : ${PLUGIN_TARGET}"
echo "  UI bundle   : ${SCRIPT_DIR}/ui/dist/app.html"
echo "  Next step   : Open Antigravity and use /avt or run avt_doctor to verify your studio."
