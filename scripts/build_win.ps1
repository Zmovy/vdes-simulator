<#
.SYNOPSIS
    One-click Windows x64 desktop bundle builder for VDES & AIS Simulation Platform.
    Pipeline: Icons -> Frontend build -> PyInstaller onedir -> Frozen smoke test -> Electron NSIS (.exe) & portable (.zip).
#>

param(
    [switch]$SkipSync
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = (Resolve-Path (Join-Path $ScriptDir "..")).Path

Write-Host "==> [1/6] Syncing Python backend environment & PyInstaller" -ForegroundColor Cyan
if (-not $SkipSync) {
    uv sync --directory (Join-Path $RepoRoot "backend") --group dev --group packaging
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

Write-Host "==> [2/6] Generating desktop icons (SVG / PNG / ICO / ICNS)" -ForegroundColor Cyan
uv run --no-sync --directory (Join-Path $RepoRoot "backend") python (Join-Path $RepoRoot "scripts\generate_icons.py")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "==> [3/6] Building production React + Vite frontend" -ForegroundColor Cyan
$FrontendDir = Join-Path $RepoRoot "frontend"
Push-Location $FrontendDir
try {
    if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
        npm ci
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    npm run build
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}

Write-Host "==> [4/6] Building PyInstaller onedir backend sidecar" -ForegroundColor Cyan
$PyDistDir = Join-Path $RepoRoot "packaging\dist"
$PyWorkDir = Join-Path $RepoRoot "packaging\build\pyinstaller"
$env:PYINSTALLER_CONFIG_DIR = Join-Path $RepoRoot "packaging\build\pyinstaller_cache"
if (Test-Path (Join-Path $PyDistDir "vdes_backend")) { Remove-Item -Recurse -Force (Join-Path $PyDistDir "vdes_backend") }
if (Test-Path $PyWorkDir) { Remove-Item -Recurse -Force $PyWorkDir }

uv run --no-sync --directory (Join-Path $RepoRoot "backend") pyinstaller `
    --noconfirm `
    --clean `
    --distpath $PyDistDir `
    --workpath $PyWorkDir `
    (Join-Path $RepoRoot "packaging\pyinstaller\vdes_backend.spec")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "==> [5/6] Running real frozen-binary smoke test (including 2-point multiprocess Sweep)" -ForegroundColor Cyan
$FrozenExe = Join-Path $PyDistDir "vdes_backend\vdes_backend.exe"
uv run --no-sync --directory (Join-Path $RepoRoot "backend") python (Join-Path $RepoRoot "scripts\smoke_test_bundle.py") --binary $FrozenExe
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "==> [6/6] Packaging Electron Windows x64 installer (.exe) & portable archive (.zip)" -ForegroundColor Cyan
$DesktopDir = Join-Path $RepoRoot "desktop"
Push-Location $DesktopDir
try {
    if (-not (Test-Path (Join-Path $DesktopDir "node_modules"))) {
        npm install --no-audit --no-fund
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    $env:CSC_IDENTITY_AUTO_DISCOVERY = "false"
    npm run dist:win
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}

Write-Host ""
Write-Host "==> Windows build complete! Artifacts in $RepoRoot\release:" -ForegroundColor Green
Get-ChildItem (Join-Path $RepoRoot "release") | Format-Table Name, Length, LastWriteTime
