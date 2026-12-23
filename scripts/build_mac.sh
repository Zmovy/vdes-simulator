#!/usr/bin/env bash
# One-click macOS desktop bundle builder:
# Frontend Vite build -> PyInstaller onedir sidecar -> Frozen binary smoke test -> Electron (.dmg + .zip)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

HOST_ARCH="$(uname -m)"
if [[ "$HOST_ARCH" == "arm64" ]]; then
  TARGET_ARCH="arm64"
else
  TARGET_ARCH="x64"
fi

SKIP_SYNC="0"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --arch)
      TARGET_ARCH="$2"
      shift 2
      ;;
    --skip-sync)
      SKIP_SYNC="1"
      shift
      ;;
    *)
      echo "Unknown argument: $1" >&2
      echo "Usage: $0 [--arch arm64|x64] [--skip-sync]" >&2
      exit 1
      ;;
  esac
done

echo "==> [1/6] Checking Python environment & packaging dependencies (arch=$TARGET_ARCH)"
if [[ "$SKIP_SYNC" != "1" ]]; then
  uv sync --directory "$REPO_ROOT/backend" --group dev --group packaging
fi

echo "==> [2/6] Generating desktop icons (SVG / PNG / ICO / ICNS)"
uv run --no-sync --directory "$REPO_ROOT/backend" python "$REPO_ROOT/scripts/generate_icons.py"

echo "==> [3/6] Building production React + Vite frontend"
if [[ ! -d "$REPO_ROOT/frontend/node_modules" ]]; then
  npm --prefix "$REPO_ROOT/frontend" ci
fi
npm --prefix "$REPO_ROOT/frontend" run build

echo "==> [4/6] Building PyInstaller onedir backend sidecar"
rm -rf "$REPO_ROOT/packaging/dist/vdes_backend" "$REPO_ROOT/packaging/build/pyinstaller"
export PYINSTALLER_CONFIG_DIR="$REPO_ROOT/packaging/build/pyinstaller_cache"
uv run --no-sync --directory "$REPO_ROOT/backend" pyinstaller \
  --noconfirm \
  --clean \
  --distpath "$REPO_ROOT/packaging/dist" \
  --workpath "$REPO_ROOT/packaging/build/pyinstaller" \
  "$REPO_ROOT/packaging/pyinstaller/vdes_backend.spec"

echo "==> [5/6] Running real frozen-binary smoke test (including 2-point multiprocess Sweep)"
uv run --no-sync --directory "$REPO_ROOT/backend" python "$REPO_ROOT/scripts/smoke_test_bundle.py" \
  --binary "$REPO_ROOT/packaging/dist/vdes_backend/vdes_backend"

echo "==> [6/6] Packaging Electron macOS application (.dmg & .zip) into release/"
if [[ ! -d "$REPO_ROOT/desktop/node_modules" ]]; then
  npm --prefix "$REPO_ROOT/desktop" install
fi
export CSC_IDENTITY_AUTO_DISCOVERY=false
npm --prefix "$REPO_ROOT/desktop" run "dist:mac:${TARGET_ARCH}"

echo ""
echo "==> macOS build complete! Artifacts in $REPO_ROOT/release:"
ls -lh "$REPO_ROOT/release"
