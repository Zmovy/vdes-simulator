# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir specification for VDES & AIS Simulation Platform backend sidecar.

Produces a self-contained directory `vdes_backend/` containing the Python runtime, FastAPI/Uvicorn,
NumPy/SciPy, all `vdes_sim` protocol/plugin/sweep modules, built-in `scenarios/*.yaml` presets,
and compiled `frontend/dist/` SPA static assets.
"""

from __future__ import annotations

from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

REPO_ROOT = Path(SPECPATH).resolve().parents[1]
BACKEND_SRC = REPO_ROOT / "backend" / "src"
LAUNCHER_ENTRY = REPO_ROOT / "backend" / "launcher.py"
SCENARIOS_DIR = REPO_ROOT / "scenarios"
FRONTEND_DIST = REPO_ROOT / "frontend" / "dist"

if not (FRONTEND_DIST / "index.html").is_file():
    raise FileNotFoundError(
        f"Missing compiled frontend build at {FRONTEND_DIST / 'index.html'}. "
        "Run `npm --prefix frontend run build` before invoking PyInstaller."
    )

# Include ONLY built-in read-only scenario YAML files (never bundle local scenarios/custom/*)
scenario_datas = [
    (str(yaml_path), "scenarios")
    for yaml_path in sorted(SCENARIOS_DIR.glob("*.yaml"))
]
if not scenario_datas:
    raise FileNotFoundError(f"No built-in scenario YAML files found in {SCENARIOS_DIR}")

datas = [
    *scenario_datas,
    (str(FRONTEND_DIST), "frontend/dist"),
]

hiddenimports = sorted(
    set(
        [
            # Uvicorn runtime dynamic imports (logging / loops / protocols / lifespan)
            "uvicorn.logging",
            "uvicorn.loops",
            "uvicorn.loops.auto",
            "uvicorn.loops.asyncio",
            "uvicorn.protocols",
            "uvicorn.protocols.http",
            "uvicorn.protocols.http.auto",
            "uvicorn.protocols.http.h11_impl",
            "uvicorn.protocols.http.httptools_impl",
            "uvicorn.protocols.websockets",
            "uvicorn.protocols.websockets.auto",
            "uvicorn.protocols.websockets.websockets_impl",
            "uvicorn.protocols.websockets.wsproto_impl",
            "uvicorn.lifespan",
            "uvicorn.lifespan.on",
            "uvicorn.lifespan.off",
            # FastAPI / Starlette / Pydantic / YAML / Async stack
            "fastapi",
            "starlette.staticfiles",
            "starlette.responses",
            "pydantic",
            "pydantic_core",
            "yaml",
            "anyio",
            "anyio._backends._asyncio",
            "h11",
            "websockets",
            # Scientific stack
            "numpy",
            "scipy",
            "scipy.stats",
            "scipy.special",
            "scipy.interpolate",
            # Project modules & dynamically registered protocol/plugin/sweep workers
            *collect_submodules("vdes_sim"),
            *collect_submodules("uvicorn"),
            *collect_submodules("websockets"),
        ]
    )
)

block_cipher = None

a = Analysis(
    [str(LAUNCHER_ENTRY)],
    pathex=[str(BACKEND_SRC)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "matplotlib",
        "IPython",
        "jupyter",
        "pytest",
        "_pytest",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

# Keep console=True so stdin/stdout pipes work reliably on Windows; Electron hides the console
# window using `windowsHide: true` when spawning the sidecar.
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="vdes_backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="vdes_backend",
)
