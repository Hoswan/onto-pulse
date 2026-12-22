#!/usr/bin/env bash
set -euo pipefail

# Install the `ontopulse` (and alias `opulse`) CLI globally on PATH from this repository.
# Prefers `uv tool install --editable` so `git pull` automatically keeps the CLI up to date.

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="${REPO_ROOT}/backend"
RUN_SETUP=0

for arg in "$@"; do
  case "$arg" in
    --setup)
      RUN_SETUP=1
      ;;
    -h|--help)
      cat <<'EOF'
Usage: ./scripts/install-cli.sh [--setup]

Installs the `ontopulse` (alias `opulse`) CLI onto your PATH in editable mode.
  --setup   Immediately launch `ontopulse setup` after installation.
EOF
      exit 0
      ;;
  esac
done

if command -v uv >/dev/null 2>&1; then
  echo "[onto-pulse] Installing CLI via uv tool (editable)..."
  uv tool install --editable "${BACKEND_DIR}" --force
  UV_BIN_DIR="$(uv tool dir --bin 2>/dev/null || echo "${HOME}/.local/bin")"
  if [[ ":${PATH}:" != *":${UV_BIN_DIR}:"* ]]; then
    uv tool update-shell >/dev/null 2>&1 || true
    echo ""
    echo "[onto-pulse] Added ${UV_BIN_DIR} via \`uv tool update-shell\` (open a new shell or run):"
    echo "    export PATH=\"${UV_BIN_DIR}:\$PATH\""
    export PATH="${UV_BIN_DIR}:${PATH}"
  fi
elif command -v pipx >/dev/null 2>&1; then
  echo "[onto-pulse] Installing CLI via pipx (editable)..."
  pipx install --editable "${BACKEND_DIR}" --force
elif command -v python3 >/dev/null 2>&1; then
  echo "[onto-pulse] Installing CLI via python3 -m pip --user (editable)..."
  python3 -m pip install --user --editable "${BACKEND_DIR}"
else
  echo "[onto-pulse] Error: Neither uv, pipx, nor python3 (>=3.12) was found on PATH." >&2
  echo "  Install uv first: curl -LsSf https://astral.sh/uv/install.sh | sh" >&2
  exit 1
fi

echo ""
if command -v ontopulse >/dev/null 2>&1; then
  echo "[onto-pulse] CLI installed: $(command -v ontopulse)"
else
  echo "[onto-pulse] CLI installed. Open a new terminal or update PATH to use \`ontopulse\`."
fi

if [[ "${RUN_SETUP}" -eq 1 ]]; then
  exec ontopulse setup
else
  echo ""
  echo "Next step — run the unified guided setup (configures workspace, auto-syncs Agent Skills & MCP config):"
  echo "  ontopulse setup"
fi
